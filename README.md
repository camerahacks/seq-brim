# Sequential brim fixer for PrusaSlicer

PrusaSlicer prints every object's brim at the start of a sequential print. All brims
at once.

Sequential brim fixer moves each object's brim in a sequential PrusaSlicer print so it prints
right before that object instead of all at the start.

Everything runs in the browser. There is no server-side code and no network
access: the G-code never leaves your machine.

[https://camerahacks.github.io/seq-brim/](https://camerahacks.github.io/seq-brim/)

![The app with the example file loaded: three objects seen from above, each brim colored by the object it now prints with, and a summary of the loops moved to each object](docs/images/opening_screenshot.png)

Would like to support my work? Buy me a coffee.

[![ko-fi](https://ko-fi.com/img/githubbutton_sm.svg)](https://ko-fi.com/J3J6BINRX)

## Files

| File | What it is |
|---|---|
| `src/index.html` | The app: layout, file picker, preview canvas, download |
| `src/styles/brand.css` | dphacks brand shared across apps: colors, type, buttons, header |
| `src/styles/style.css` | This app's layout |
| `src/img/dphacks-logo.png` | dphacks logo, shown in the header |
| `src/img/favicon-32.png`, `src/img/apple-touch-icon.png` | dphacks.com favicon: browser tab and home-screen icons |
| `src/seqbrim-core.js` | The G-code logic (parse, assign brim loops, rewrite) |
| `src/example.gcode` | Example file: three shapes, each with a brim, plus a skirt |
| `src/example.js` | The same example wrapped as a script, which the page loads on open. Generated: run `python3 tools/make_example.py` after changing `example.gcode` |
| `tools/make_example.py` | Rebuilds `src/example.js` from `src/example.gcode` |
| `seqbrim.py` | Same logic in Python, for the command line or PrusaSlicer post-processing |
| `Dockerfile` | Optional: serves the app with nginx |

## Run it

App is live on [https://camerahacks.github.io/seq-brim/](https://camerahacks.github.io/seq-brim/) but pick one of the options below if you prefer to run it yourself.

Pick one:

1. **Just open it.** Download the ```zip``` file from this repo, extract the contents and double-click `src/index.html`. Works offline in any modern browser.
2. **Any static web server**, e.g. from the `src` folder:
   `python3 -m http.server 8080` then open http://localhost:8080
3. **Docker:**
   ```
   docker build -t seqbrim .
   docker run -d --name seqbrim -p 8080:80 --restart unless-stopped seqbrim
   ```
   then open http://your-server:8080
4. **Existing web server** (nginx, Caddy, Apache, NAS, Home Assistant `www`,
   GitHub Pages): copy the files in `src/` into any folder it serves.

## Python script

```
python3 seqbrim.py input.gcode -o output.gcode
python3 seqbrim.py input.gcode --dry-run      # report only
```

As a PrusaSlicer post-processing script (Print Settings > Output options):

```
"C:\Python312\python.exe" "C:\Tools\seqbrim.py";
/usr/bin/python3 /home/me/seqbrim.py;
```

Needs plain-text G-code: turn off Printer Settings > General > Binary G-code,
or convert with File > Convert.

## Keeping the two versions in step

`src/seqbrim-core.js` is a line-by-line port of `seqbrim.py`. The goal is to keep both
the ```JS``` and ```PY``` codebase in sync.
