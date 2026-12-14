from .config import env
from .server import create_app

create_app().run(host=env("HOST", "127.0.0.1"), port=int(env("PORT", "8000")), threaded=True)
