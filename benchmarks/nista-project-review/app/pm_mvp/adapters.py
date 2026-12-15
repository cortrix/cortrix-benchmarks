"""Agent adapter boundary. Only the DeepSeek Harness implementation is enabled."""
import asyncio
import json
import os
import signal
import sys
from abc import ABC,abstractmethod
from .data import DATA
from .settings import CODE_DIR


class AgentAdapter(ABC):
    version='1'

    @abstractmethod
    async def start_run(self,run_id,request):
        pass

    @abstractmethod
    def get_status(self,process):
        pass

    @abstractmethod
    async def cancel(self,process):
        pass


class DshAdapter(AgentAdapter):
    async def start_run(self,run_id,request):
        env={key:os.environ[key] for key in ('PATH','LANG') if key in os.environ}
        env['PM_DATA_DIR']=str(DATA)
        for key in ('PM_APP_URL','PM_PROXY_URL','PM_CORE_URL','PM_CODE_DIR'):
            if key in os.environ:env[key]=os.environ[key]
        process=await asyncio.create_subprocess_exec(sys.executable,'-m','pm_mvp.worker',run_id,
            cwd=CODE_DIR,env=env,stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,stderr=asyncio.subprocess.PIPE,start_new_session=True)
        return process,json.dumps(request).encode()

    def get_status(self,process):
        return 'running' if process.returncode is None else 'exited'

    async def cancel(self,process):
        if process.returncode is None:
            try:
                os.killpg(process.pid,signal.SIGTERM)
                await asyncio.wait_for(process.wait(),timeout=2)
            except asyncio.TimeoutError:
                os.killpg(process.pid,signal.SIGKILL)
                await process.wait()
            except ProcessLookupError:
                pass


ADAPTERS={'dsh':DshAdapter()}
