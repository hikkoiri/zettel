import threading

import settings
from slack_app import create_socket_mode_handler
from web_app import app as web_app


def main():
    socket_mode_handler = create_socket_mode_handler()
    web_thread = threading.Thread(
        target=web_app.run,
        kwargs={
            "host": settings.WEB_HOST,
            "port": settings.WEB_PORT,
            "threaded": True,
            "use_reloader": False,
        },
        name="flask-web",
        daemon=True,
    )
    web_thread.start()
    socket_mode_handler.start()


if __name__ == "__main__":
    main()
