"""Exercise native Prometheus validation and MCP image transport in the built images."""

import subprocess
import sys

CHECK = r"""
import asyncio, io, json, tempfile
from pathlib import Path
from unittest.mock import patch
from PIL import Image
from hassio_mcp.cameras import image_result
from hassio_mcp.config import Settings
from hassio_mcp.integrations import ExternalServices
from hassio_mcp.review import ReviewStore
from hassio_mcp.service_config import ServiceConfig
from hassio_mcp.server import build_server

async def main():
    with tempfile.TemporaryDirectory() as directory:
        root=Path(directory)
        source=root/'prometheus.yml'
        original='scrape_configs:\n  - job_name: fixture\n    scrape_interval: 30s\n    basic_auth:\n      username: fixture\n      password: private-fixture-credential\n    static_configs:\n      - targets: ["localhost:9999"]\n'
        source.write_text(original)
        settings=Settings(data_dir=root/'state',management_writes_enabled=True,external_services=[{'name':'p','kind':'prometheus','url':'http://unused','allow_writes':True,'resources':{'main':{'file':str(source),'format':'prometheus','allowed_fields':['/scrape_configs']}}}])
        manager=ServiceConfig(ExternalServices(settings),None,ReviewStore(settings))
        p=await manager.propose('p','main',[{'op':'replace','path':'/scrape_configs/0/scrape_interval','value':'60s'}])
        assert 'private-fixture-credential' not in json.dumps(p)
        assert source.read_text()==original
        await manager.apply(p['proposal_id'],p['digest'])
        assert '60s' in source.read_text() and 'private-fixture-credential' in source.read_text()
        restore=await manager.restore(p['proposal_id'])
        await manager.apply(restore['proposal_id'],restore['digest'])
        assert source.read_text()==original
        try:
            await manager.propose('p','main',[{'op':'add','path':'/scrape_configs/0/invalid_native_field','value':True}])
        except ValueError as exc:
            assert 'Promtool rejected' in str(exc)
        else: raise AssertionError('Native validator accepted an invalid scrape configuration')
        assert source.read_text()==original
        blob=io.BytesIO();Image.new('RGB',(256,128)).save(blob,'JPEG')
        async def snapshot(self,entity_id,max_edge): return image_result(blob.getvalue(),'image/jpeg',{'entity_id':entity_id},max_edge)
        with patch('hassio_mcp.cameras.Cameras.snapshot',snapshot):
            server=build_server(settings)
            result=await server.call_tool('camera_snapshot',{'entity_id':'camera.fixture','max_edge':128})
            content=result[0] if isinstance(result,tuple) else result
            assert any(item.type=='image' and item.mimeType=='image/jpeg' for item in content)
        print('Native promtool rejection/acceptance, credential-preserving approved file patch/restore, and MCP image content passed')
asyncio.run(main())
"""


for image in sys.argv[1:]:
    subprocess.run(
        [
            "docker",
            "run",
            "--rm",
            "-i",
            "--network",
            "none",
            "--entrypoint",
            "python",
            image,
            "-",
        ],
        input=CHECK,
        text=True,
        check=True,
    )
