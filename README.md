# iByte

iOS UI automation with a browser dashboard. Scripts use the Far_Auto `automator` API.

## Requirements
- macOS with Xcode, Python 3.11+
- Appium 3 with the XCUITest driver
- libimobiledevice (`brew install libimobiledevice ideviceinstaller`), ffmpeg for screen recording

## Setup
```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
cat > tools/ibyte.local.env <<'X'
export IBYTE_TEAM_ID=XXXXXXXXXX
export IBYTE_WDA_BUNDLE_ID=com.example.WebDriverAgentRunner
X
```

## Use
```bash
tools/serve.sh          # dashboard on http://127.0.0.1:8090
tools/test.sh           # unit tests
```
Add phones on the Phones page. Scripts live in `scripts/` or `projects/<name>/` with a `project.json`.
