# iByte

iByte runs UI tests on real iPhones and iPads, straight from your Mac. You write short Python
scripts, plug a phone in, and drive everything from a dashboard in your browser: start runs,
watch them live, poke around a screen to find the element you need, and read the report when
it's done.

It sits on top of Appium and Apple's XCUITest, but you rarely have to think about either.
The dashboard handles the fiddly parts of real-device testing for you: pairing, signing,
locked screens and the passcode prompts iOS throws at you.

## What you get

- **Run page.** Pick a script and a phone, press Run, and follow the log as it happens. If the
  phone is busy, your run waits in a queue and starts on its own.
- **Inspector.** See the phone's screen in the browser, hover over anything to see what it is,
  and copy a ready-made script line for it. Turn on the recorder and every tap you make becomes
  a line of your script.
- **Phones page.** Add a new phone in a few clicks. It walks you through trusting the Mac,
  Developer Mode and signing, and tells you exactly what to tap on the phone when it needs you.
- **Reports.** Every run keeps its log, a screenshot per step and a pass/fail per check. Download
  any report as a single HTML file you can mail around.
- **Checks before every run.** The phone is plugged in, unlocked, signed and won't lock itself
  halfway through. If something's off, the run tells you what to do instead of failing later.

## What you need

- A Mac with Xcode installed (open it once so it finishes setting up)
- Python 3.11 or newer
- Node.js, for Appium
- An Apple ID. A free one works, but its signing lasts 7 days, so you'll re-sign each week.
  A paid developer account lasts a year.
- An iPhone or iPad on iOS 17 or later, with a data cable

## Getting started

**1. Get the code and the Python packages**

```bash
git clone https://github.com/ivx22/ibyte-public.git ibyte
cd ibyte
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

**2. Install Appium and the tools that talk to the phone**

```bash
npm install -g appium
appium driver install xcuitest
brew install libimobiledevice ideviceinstaller ffmpeg
```

ffmpeg is only needed if you want to record the phone's screen.

**3. Tell iByte who signs the test helper**

iOS only runs XCUITest's helper app if it's signed by your Apple team. Create
`tools/ibyte.local.env` (it stays on your Mac and never goes to git):

```bash
export IBYTE_TEAM_ID=XXXXXXXXXX
export IBYTE_WDA_BUNDLE_ID=com.yourname.WebDriverAgentRunner
```

Your team ID is on developer.apple.com under Membership, or in Xcode under Settings → Accounts.
The bundle ID can be anything unique to you. You can change both later on the Settings page.

**4. Start the dashboard**

```bash
tools/serve.sh
```

Open **http://127.0.0.1:8090**. The dashboard starts Appium for you if it isn't running.

## Adding a phone

1. Plug the phone in and unlock it. Tap **Trust** when it asks about this computer.
2. Turn on Developer Mode: **Settings → Privacy & Security → Developer Mode**. The phone restarts.
3. On the dashboard, open **Phones → Add a phone**, pick it, give it a name and press **Start**.

The setup checks each step and waits for you when something needs doing on the phone. The first
time, it signs the helper app, and the phone asks you to trust your developer certificate:
**Settings → General → VPN & Device Management → your account → Trust**.

The first run after connecting may also show *Enable UI Automation* on the phone. Enter your
passcode and the run carries on.

## Writing a script

A script is a plain Python file. Each `test_case` is one line in the report, and each `step`
gets its own screenshot.

```python
import automator as a

with a.test_case("LOGIN-1", "Sign in with a valid account"):
    with a.step("Open the app"):
        a.require(a.launch_app("com.example.shop"), "the app opened")

    with a.step("Sign in"):
        a.click_text("Sign in", exact=True, timeout_ms=5000)
        a.click_id("email")
        a.input_text("tester@example.com")
        a.click_text("Continue", exact=True)

    with a.step("Home screen"):
        a.require(a.wait_for_text("Welcome", timeout_ms=8000), "home screen is shown")
```

`require` stops the case when it fails; `check` records a failure and carries on.
The Inspector gives you lines like these for any element on screen, so you rarely type selectors
by hand.

Scripts live in a project folder with a `project.json` that names the app:

```json
{
  "id": "shop",
  "name": "Shop app",
  "app": "com.example.shop",
  "scripts": { "login.py": { "title": "Sign in", "est_sec": 60 } }
}
```

Put your own projects in `projects/<name>/`. That folder is ignored by git, so app-specific
tests stay private. The `scripts/` folder holds a few checks that use Apple's Settings app,
which are handy for testing a new phone or the setup itself.

## Running without the dashboard

```bash
.venv/bin/python -m runner.run scripts/settings_spike.py --bundle-id com.apple.Preferences --udid <UDID>
```

Results land in `results/<run>/result.json`, the log in `logs/`, and screenshots in `files/`.

## Settings

The Settings page covers the things you're most likely to tweak: whether runs check Auto-Lock
first, whether the app starts fresh, how long a run waits for you, how many screenshots go in a
report, the inspector's idle timeout, the Appium address and your signing details. It also shows
how much disk your runs use and can clear out old ones.

## When something goes wrong

- **"Developer App Certificate is not trusted"**: trust it on the phone under
  Settings → General → VPN & Device Management.
- **The run is waiting for the passcode**: the phone is showing *Enable UI Automation*. Enter
  the passcode on the phone.
- **Signing expired**: free accounts expire after 7 days. Press **Re-sign** on the phone's card,
  or run `tools/resign_wda.sh --udid <UDID> --resign`.
- **A phone shows "not supported by Xcode"**: your Xcode no longer supports that iOS version.
  Update the phone, or use an Xcode that still supports it.

## Tests

```bash
tools/test.sh
```

The unit tests need no phone and run in a couple of seconds.

## How it's laid out

| Folder | What's in it |
|---|---|
| `core/` | The scripting API your scripts import (`automator`, `testkit`) |
| `bridge/` | Turns that API into XCUITest calls through Appium |
| `runner/` | Running a script, phone checks, signing, the inspector |
| `server/` | The dashboard's API |
| `web/` | The dashboard itself |
| `scripts/` | Example checks on Apple's Settings app |
| `tools/` | Start the server, run tests, re-sign the helper app |

## License

MIT. See [LICENSE](LICENSE).
