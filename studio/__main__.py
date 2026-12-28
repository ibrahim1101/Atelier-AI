import os
import uvicorn

if __name__ == '__main__':
    from studio import core
    core.init()
    cfg = core.settings()
    bind_host = '0.0.0.0' if (cfg.get('remote_mode') and cfg.get('remote_pin')) else '127.0.0.1'
    from studio import api
    server = uvicorn.Server(uvicorn.Config(api.app, host=bind_host,
        port=int(os.environ.get('SLUMDAWG_PORT', '8765')), timeout_graceful_shutdown=5))
    api.set_shutdown_hook(lambda: setattr(server, 'should_exit', True))
    server.run()
