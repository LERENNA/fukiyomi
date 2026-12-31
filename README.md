<img src="assets/logo.png" width="96" alt="Fukiyomi logo">

# Fukiyomi

Translates Japanese manga into English on this PC: finds the text, reads it, translates it, removes the Japanese and letters the English. Then read it in the app, or export it.

> **Early version, for Windows.** There's no download or easy installer yet, so for now this is the source code. A first-time setup that fetches the models is planned.

**What it does**
- Opens PDF, CBZ, CBR, ZIP, 7z, EPUB, pictures and whole folders, many chapters at once
- Runs on your own PC, with local models through LM Studio. Online translators are optional and off by default
- Uses NVIDIA cards (CUDA) to find text, and has an editor, a reader, a glossary for each series, and CBZ and PNG export
- Carries on where it left off if it's closed or crashes

**What to expect**
- It's a machine translation. Names, jokes and sound effects can be wrong, so check pages before relying on them.
- The recommended model, Gemma 4 31B, needs about 20 GB of free graphics memory. It was built and tested on one PC with an RTX 4090. Smaller cards haven't been tested.
- Real webtoons, Kindle files and the online translators haven't been tested yet.

## Using it
1. Double-click **Fukiyomi** on the desktop.
2. **Add manga** for files, or **Add folders** for whole folders with everything inside them: PDF, CBZ, CBR, ZIP, 7z, EPUB, Kindle files without copy protection, and pictures. Drag and drop works too. Your files are copied, never changed.
3. Pick a translator and press **Add and translate**. The Queue shows progress, and you can add as many chapters as you like at once. You can close the app: it carries on when you open it again.
4. When it asks, check the title and author. With several new series there's one list, and one button to say yes to all.
5. **Read** it, or **Edit** it: click a line to change it, drag it to move it, or ask for a new translation.
6. **Export** as CBZ or PNG.

Names not right? Open the series, then **Names and terms**. Your spellings are used on every page translated from then on.

## Good to know
- Local translators need **LM Studio** installed. The app starts its server and loads the model for you.
- Translating is about twice as slow when other apps use a lot of graphics memory. Closing browsers and games helps; the Queue tells you when it matters.
- An NVIDIA card finds text about 50 times faster. Without one the app still works, just slower.
- Nothing leaves the PC unless you turn on online translators or title lookup in Settings.
- Everything is in `Manga Translator` in your user folder: your library, and the app itself in `App`. To back up, copy `library.db` and `chapters` while the app is closed.
- If something goes wrong, details are in `engine.log` in that folder.

## Running it from source
You need Windows, Python 3.14, Node.js and LM Studio.
- Python parts: `engine/requirements.txt`. Interface: `npm install` and `npx vite build` in `app`.
- Models go in `models/` and aren't included here: the Koharu Layout HighRes detector, Hayai OCR v2.7, the LaMa manga weights and the SigLIP 2 config. The weights for LaMa were converted from ONNX to safetensors, and there's no script for that here yet. The exact files are listed under `health` in `engine/mangatl/server.py`.
- 7-Zip (`7z.exe`, `7z.dll`) goes in `tools/7zip`. NVIDIA's CUDA 13 and cuDNN 9 files go in `models/cuda`, and are optional.
- Tests need no models: `python -m pytest`.

## Licence
No licence has been chosen yet, so all rights are reserved for now. Parts made by others keep their own licences: see [NOTICE.md](NOTICE.md).

Only translate manga you have the right to use.
