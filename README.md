# Zettel

![icon](assets/zettel-icon.png)

This app sends text, QR codes, and images to a network receipt printer through
either a local Flask page or a direct message to the Slack bot. Both interfaces
use the same printer configuration and shared, persistent shopping list.

## Installation

Create and activate a virtual environment, then install the dependencies:

```sh
python3 -m venv .venv
source .venv/bin/activate
./.venv/bin/python -m pip install -r requirements.txt
cp .env.example .env
```

If pip reports `externally-managed-environment`, it is using Homebrew's
system Python instead of the virtual environment. Run the install command
through `./.venv/bin/python` as above; don't use `--break-system-packages`.

Edit `.env` with your printer address and Slack tokens. The app loads this file
at startup. Flask's session-signing key is generated internally at startup, so
no key needs to be configured.

### Environment variables

| Variable          | Default     | Purpose                                 |
| ----------------- | ----------- | --------------------------------------- |
| `PRINTER_IP`      | `10.0.7.1`  | Network printer address                 |
| `PRINTER_PROFILE` | `TM-T88V`   | ESC/POS printer profile                 |
| `PRINTER_TIMEOUT` | `60`        | Printer connection timeout in seconds   |
| `MAX_TEXT_LENGTH` | `1000`      | Maximum printable characters            |
| `WEB_HOST`        | `127.0.0.1` | Flask bind address                      |
| `WEB_PORT`        | `5000`      | Flask port                              |
| `SLACK_BOT_TOKEN` | —           | Required Slack bot token (`xoxb-...`)   |
| `SLACK_APP_TOKEN` | —           | Required Socket Mode token (`xapp-...`) |

The printer uses python-escpos's default network port.

## Create the Slack app and get its tokens

1. Open [Your Apps](https://api.slack.com/apps), select **Create New App** >
   **From an app manifest**, choose your workspace, and paste the contents of
   [`manifest.json`](./manifest.json).
2. The manifest enables Socket Mode, App Home, interactivity, and the bot
   scopes it needs, including `files:read` for image attachments. If changing
   an existing app, open **App Manifest**, apply the updated manifest, then
   reinstall the app to grant any new scopes and event subscriptions.
3. Get `SLACK_BOT_TOKEN` (`xoxb-...`) from **OAuth & Permissions** >
   **OAuth Tokens for Your Workspace**. Install the app to your workspace first
   if the token is not shown.
4. Get `SLACK_APP_TOKEN` (`xapp-...`) from **Basic Information** >
   **App-Level Tokens** > **Generate Token and Scopes**. Add the
   `connections:write` scope, generate the token, and copy it.
5. Add both tokens to `.env` for local use, or to your host's secret store for
   deployment. Do not commit the tokens.

If Slack says that sending messages to the app is disabled, open the app's
**App Home** settings, enable the **Messages Tab**, and make sure it is not
read-only. Apply the manifest above and reinstall the app if Slack asks.

## Run and deploy the Slack bot

The Socket Mode bot must run as a continuously running Python process on a
host that can reach the printer. No public Slack request URL is needed.
Install the requirements on that host, set `SLACK_BOT_TOKEN`,
`SLACK_APP_TOKEN`, and any printer settings there, then run the bot under the
host's service manager or worker process:

```sh
./.venv/bin/python slack_app.py
```

Use a restart policy so the process starts again if it stops. To run the bot
and website together, run:

```sh
./.venv/bin/python run.py
```

This is a Bolt for Python app, so `slack deploy` is not the deployment command;
run the Python process on your own always-on host.

`run.py` serves the website with Waitress, a production WSGI server, binding to
localhost by default at <http://127.0.0.1:5000>. You can also run the website
alone with `./.venv/bin/python web_app.py`. On the website, choose Text, QR
code, or Image before printing. Images can be PNG, JPG/JPEG, GIF, BMP, or
WebP. They are converted for the printer and resized to fit its width; there is
no application-level upload-size or pixel-count limit.

Web print forms let you choose 1–20 copies and whether to cut after printing.
Cutting is enabled by default; when enabled, the printer cuts after each copy.
When cutting is disabled, a blank line is added after each copy.
These options are available for text, QR codes, images, and the shopping list.

Open **Shopping list** on the website to add or remove groceries and print the
list. In Slack, open the app's **Home** tab to use **Add grocery**, **Remove**,
**Print list**, and **Print settings**. The settings modal saves copies (1–20)
and cut-after-print preferences per Slack user; those settings apply to that
user's direct-message and shopping-list prints. New users default to one copy
with cutting enabled. The website and Slack share one shopping list, and both
the list and Slack preferences are stored in the `shopping_list.db` file
beside the app. Printing leaves list items saved; remove them explicitly when
you no longer need them. Back up this database file when moving or
reinstalling the service.

In a direct message to the Slack bot, send normal text to print it as text.
Start a message with `qr:` to print its remaining content as a QR code, for
example `qr: https://example.com`. Attach one supported image to print it.
Messages in channels are ignored. The bot adds `:hourglass_flowing_sand:` while
printing, then replaces it with `:white_check_mark:` on success or `:x:` on
failure. Error details are posted in a code block in the message thread.

### Install as a Linux service with systemd

The sample [zettel.service](./zettel.service) runs the Slack bot and website as
the Linux user `carlo`. It assumes the project is installed at
`/home/carlo/Desktop/zettel`; update the paths in the unit if needed. Install
dependencies in `.venv` and configure `.env` first. The service user must be
able to read `.env`, write to the project directory (for the shopping-list
database), and reach the printer.

```sh
chmod 600 /home/carlo/Desktop/zettel/.env
sudo cp zettel.service /etc/systemd/system/zettel.service
sudo systemctl daemon-reload
sudo systemctl enable --now zettel
sudo systemctl status zettel
```

Follow logs with `sudo journalctl -u zettel -f`. After editing the unit, run
`sudo systemctl daemon-reload`; after changing `.env`, restart with
`sudo systemctl restart zettel`.

The website binds to `127.0.0.1` by default. To access it remotely, configure
`WEB_HOST` deliberately and keep it on a trusted network.

## GitHub Actions secrets

The only secret required by the current workflows is:

- `SLACK_PROD_WEBHOOK_URL` — Slack incoming webhook used to report failed
  `Python CI` and `merge dependency updates` runs.

The CI and Dependabot workflows need no secrets. There is no deployment
workflow; `SLACK_BOT_TOKEN` and `SLACK_APP_TOKEN` belong in the deployed host's
secret store, not GitHub Actions, unless you later add a GHA deployment job.
