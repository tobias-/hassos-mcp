"""Reviewed local fog estimation from fixed landmarks and recorded weather."""

import asyncio
import base64
import io
import json
import logging
import math
import time
from datetime import UTC, datetime, timedelta
from statistics import median

from PIL import Image, ImageStat
from pydantic import BaseModel, ConfigDict, Field, model_validator

from .changes import canonical
from .frigate import Frigate, timestamp
from .ha import HAError, HomeAssistant, entity
from .integrations import ExternalServices
from .review import ReviewStore

OUTPUTS = ("sensor.bicycle_fog_status", "sensor.bicycle_fog_confidence")
OWNER = "hassio_mcp_local_fog"
WEATHER = {"temperature", "humidity", "wind_speed", "rain_rate"}


class FogConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    profile: str
    camera: str
    regions: list[tuple[int, int, int, int]] = Field(min_length=3, max_length=8)
    clear_day: str
    clear_night: str
    weather: dict[str, str]
    interval_seconds: int = Field(default=300, ge=60, le=3600)

    @model_validator(mode="after")
    def check_inputs(self):
        if (
            set(self.weather) not in (WEATHER, WEATHER - {"rain_rate"} | {"rain_total"})
            or len(set(self.weather.values())) != 4
        ):
            raise ValueError(
                "Select distinct temperature, humidity, wind_speed and rain_rate sensors"
            )
        for value in self.weather.values():
            entity(value, "sensor")
        for i, (left, top, right, bottom) in enumerate(self.regions):
            if left < 0 or top < 0 or right - left < 8 or bottom - top < 8:
                raise ValueError("Each ROI must span at least 8 pixels on both axes")
            if any(
                left < x2 and right > x1 and top < y2 and bottom > y1
                for x1, y1, x2, y2 in self.regions[:i]
            ):
                raise ValueError("Choose distinct non-overlapping landmarks")
        for at in (self.clear_day, self.clear_night):
            timestamp(at)
        if self.clear_day == self.clear_night:
            raise ValueError("Select separate confirmed clear day and night references")
        return self


def features(image, regions):
    result = []
    for left, top, right, bottom in regions:
        if right > image.width or bottom > image.height:
            raise ValueError("Landmark is outside the source frame")
        patch = image.crop((left, top, right, bottom)).convert("L")
        stat = ImageStat.Stat(patch)
        result.append([stat.mean[0], stat.stddev[0]])
    return result


def estimate(samples, baseline, weather):
    def unknown(reason):
        return {"status": "unknown", "confidence": None, "reason": reason}

    if weather["rain_rate"] > 0:
        return unknown("recent precipitation or wet lens")
    ratios = []
    for i, (ref_light, ref_contrast) in enumerate(baseline):
        light = median(sample[i][0] for sample in samples)
        contrast = [sample[i][1] for sample in samples]
        if ref_contrast < 4 or ref_light < 2 or light < 1 or light > 249:
            return unknown("insufficient landmark detail")
        if max(contrast) - min(contrast) > max(4, ref_contrast * 0.25):
            continue  # transient headlights or moving objects
        if i == 0:
            if (
                not 0.6 <= (light + 1) / (ref_light + 1) <= 1.65
                or not 0.65 <= median(contrast) / ref_contrast <= 1.5
            ):
                return unknown("near landmark indicates exposure, IR or lens change")
        else:
            ratios.append(median(contrast) / ref_contrast)
    if (
        max(s[0][1] for s in samples) - min(s[0][1] for s in samples)
        > max(4, baseline[0][1] * 0.25)
        or len(ratios) < 2
        or max(ratios) - min(ratios) > 0.32
    ):
        return unknown("insufficient stable agreeing landmarks")
    ratio = median(ratios)
    # Magnus dew-point estimate with Celsius temperature and RH percent.
    temp = weather["temperature"]
    gamma = math.log(weather["humidity"] / 100) + 17.62 * temp / (243.12 + temp)
    dew_point = 243.12 * gamma / (17.62 - gamma)
    if ratio >= 0.78:
        status = "clear"
    elif (
        weather["humidity"] < 82 or weather["wind_speed"] > 8 or temp - dew_point > 3.5
    ):
        return unknown("weather does not corroborate reduced contrast")
    else:
        status = (
            "dense fog"
            if ratio < 0.30
            else "ground fog"
            if ratio < 0.55
            else "possible mist"
        )
    return {
        "status": status,
        "confidence": round(
            100
            * min(1, len(ratios) / (len(baseline) - 1))
            * (1 - min(1, max(ratios) - min(ratios)))
        ),
        "contrast_ratio": round(ratio, 3),
        "reason": "landmark agreement; confidence is a heuristic score",
    }


class Fog:
    def __init__(self, ha, services, reviews):
        self.ha, self.frigate, self.reviews = ha, Frigate(services), reviews
        with reviews.db() as db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS fog (id INTEGER PRIMARY KEY CHECK(id=1), plan TEXT, health TEXT)"
            )
            db.execute("INSERT OR IGNORE INTO fog VALUES(1,'null','{}')")

    def status(self):
        with self.reviews.db() as db:
            p, h = db.execute("SELECT plan,health FROM fog WHERE id=1").fetchone()
        return {
            "plan": json.loads(p),
            "health": json.loads(h),
            "outputs": list(OUTPUTS),
        }

    async def metrics(self, cfg, at):
        blocks = await self.frigate.frame_at(cfg.profile, cfg.camera, at, 4096)
        meta = json.loads(blocks[0].text)
        if (meta["width"], meta["height"]) != (
            meta["original_width"],
            meta["original_height"],
        ):
            raise ValueError("Source exceeds supported native calibration dimensions")
        with Image.open(io.BytesIO(base64.b64decode(blocks[1].data))) as image:
            return features(image, cfg.regions)

    async def weather(self, cfg, at):
        end = datetime.fromtimestamp(timestamp(at), UTC)
        ids = [*cfg.weather.values(), "sun.sun"]
        rows = await self.ha.request(
            "GET",
            "/api/history/period/" + (end - timedelta(minutes=60)).isoformat(),
            params={"filter_entity_id": ",".join(ids), "end_time": end.isoformat()},
        )
        series = {x[0]["entity_id"]: x for x in rows if x}
        values = {}
        stamps = {}
        for key, name in cfg.weather.items():
            samples = series.get(name, [])
            if not samples:
                raise ValueError("Missing Recorder coverage for " + key)
            latest = samples[-1]
            stamps[key] = latest.get("last_updated") or latest["last_changed"]
            unit = latest.get("attributes", {}).get("unit_of_measurement")
            values[key] = float(latest["state"])
            if key == "rain_total":
                readings = [float(x["state"]) for x in samples]
                if not all(math.isfinite(x) and x >= 0 for x in readings) or any(
                    b < a for a, b in zip(readings, readings[1:])
                ):
                    raise ValueError("Rain counter reset or unavailable")
                first = datetime.fromisoformat(
                    samples[0].get("last_updated") or samples[0]["last_changed"]
                )
                if first > end - timedelta(minutes=55):
                    raise ValueError("Insufficient rain counter history")
                values["rain_rate"] = readings[-1] - readings[0]
            if key == "rain_rate":
                values[key] = max(float(x["state"]) for x in samples)
            if (
                unit
                not in {
                    "humidity": {"%"},
                    "rain_rate": {"mm/h", "mm/hr", "in/h"},
                    "rain_total": {"mm", "in"},
                    "temperature": {"°C", "°F"},
                    "wind_speed": {"m/s", "km/h", "mph"},
                }[key]
            ):
                raise ValueError("Unsupported weather unit for " + key)
            if unit == "°F":
                values[key] = (values[key] - 32) * 5 / 9
            if unit == "km/h":
                values[key] /= 3.6
            if unit == "mph":
                values[key] *= 0.44704
            if not math.isfinite(values[key]):
                raise ValueError("Missing numeric weather observation")
        if (
            not 0 < values["humidity"] <= 100
            or values["wind_speed"] < 0
            or values["rain_rate"] < 0
            or not -70 < values["temperature"] < 65
        ):
            raise ValueError("Weather observation outside supported range")
        sun = series.get("sun.sun", [{}])[-1].get("state")
        if sun not in ("above_horizon", "below_horizon"):
            raise ValueError("Missing daylight history")
        return values, stamps, "day" if sun == "above_horizon" else "night"

    async def calibrate(self, config):
        c = FogConfig.model_validate(config)
        baseline = {}
        for phase, at in (("day", c.clear_day), ("night", c.clear_night)):
            wx, _, actual = await self.weather(c, at)
            if actual != phase or wx["rain_rate"] > 0:
                raise ValueError(
                    "Reference must match day/night with dry weather history"
                )
            baseline[phase] = await self.metrics(c, at)
            if any(contrast < 4 for _, contrast in baseline[phase]):
                raise ValueError("Choose clearer, higher-contrast landmarks")
        return {"config": c.model_dump(mode="json"), "baseline": baseline}

    async def evaluate(self, plan, at):
        c = FogConfig.model_validate(plan["config"])
        now = datetime.fromtimestamp(timestamp(at), UTC)
        try:
            wx, stamps, phase = await self.weather(c, at)
            samples = [
                await self.metrics(c, (now - timedelta(seconds=d)).isoformat())
                for d in (4, 2, 0)
            ]
            return {
                **estimate(samples, plan["baseline"][phase], wx),
                "phase": phase,
                "weather": wx,
                "weather_timestamps": stamps,
                "frame_requested_at": at,
            }
        except (ValueError, HAError, TimeoutError, KeyError, TypeError):
            return {
                "status": "unknown",
                "confidence": None,
                "reason": "Missing recording, weather history, or camera coverage. Check the profile, weather units and landmark coordinates.",
                "frame_requested_at": at,
            }

    async def propose(self, config):
        plan = await self.calibrate(config) if config is not None else None
        before = self.status()["plan"]
        return self.reviews.propose(
            {
                "kind": "fog",
                "before": before,
                "after": plan,
                "outputs": list(OUTPUTS),
                "effects": "Enable, replace or stop the persistent local detector. Publishes two HA sensor states; existing automations may observe changes. No alerts are created.",
            }
        )

    async def apply(self, proposal_id, approved_digest):
        async def perform(p):
            with self.reviews.db() as db:
                changed = db.execute(
                    "UPDATE fog SET plan=?,health=? WHERE id=1 AND plan=?",
                    (
                        canonical(p["after"]),
                        canonical({"pending": True}),
                        canonical(p["before"]),
                    ),
                ).rowcount
                if changed != 1:
                    raise ValueError("Detector changed. Propose again.")
            return {"enabled": p["after"] is not None}

        return await self.reviews.apply(proposal_id, approved_digest, "fog", perform)

    async def publish(self, report, plan):
        for name, value in zip(OUTPUTS, (report["status"], report["confidence"])):
            try:
                current = await self.ha.request("GET", "/api/states/" + name)
                if current.get("attributes", {}).get("source") != OWNER:
                    raise ValueError(
                        "Output entity is already owned by another integration"
                    )
            except HAError as exc:
                if exc.status != 404:
                    raise
            if self.status()["plan"] != plan:
                return
            await self.ha.request(
                "POST",
                "/api/states/" + name,
                body={
                    "state": str(value) if value is not None else "unavailable",
                    "attributes": {"source": OWNER, **report},
                },
            )

    async def tick(self):
        state = self.status()
        plan, health = state["plan"], state["health"]
        if not self.reviews.settings.management_writes_enabled:
            return
        if not plan and not health.get("pending"):
            return
        if (
            plan
            and time.time() - health.get("checked", 0)
            < plan["config"]["interval_seconds"]
        ):
            return
        # Finished recording segments avoid treating a stale last camera image as current.
        at = datetime.fromtimestamp(time.time() - 60, UTC).isoformat()
        report = (
            await self.evaluate(plan, at)
            if plan
            else {
                "status": "unavailable",
                "confidence": None,
                "reason": "Detector disabled",
            }
        )
        try:
            await self.publish(report, plan)
        except (HAError, ValueError, TimeoutError):
            report["publish_error"] = (
                "Check HA access and ownership of both output entities"
            )
            if not plan:
                report["pending"] = True
        with self.reviews.db() as db:
            db.execute(
                "UPDATE fog SET health=? WHERE id=1 AND plan=?",
                (canonical({**report, "checked": time.time()}), canonical(plan)),
            )


async def monitor(settings):
    fog = Fog(
        HomeAssistant(settings), ExternalServices(settings), ReviewStore(settings)
    )
    while True:
        try:
            await fog.tick()
        except Exception:
            logging.getLogger(__name__).error(
                "Fog detector cycle failed. Check local configuration and HA connectivity."
            )
        await asyncio.sleep(10)
