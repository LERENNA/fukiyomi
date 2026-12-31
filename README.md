<img src="assets/logo.png" width="96" alt="Fukiyomi logo">

# Fukiyomi

Translates Japanese manga into English on this PC: finds the text, reads it, translates it, removes the Japanese and letters the English. Then read it in the app, or export it.

> **Early version, for Windows 10 and 11.** Tested on one gaming PC and on clean Windows machines in the cloud so far, so expect rough edges.

## Installing it
1. Download **Fukiyomi-Setup** from [Releases](https://github.com/LERENNA/fukiyomi/releases) and open it. It isn't signed, so Windows may say it protected your PC: choose **More info**, then **Run anyway**.
2. Fukiyomi checks your PC, suggests a translator that fits your graphics card, and downloads what it needs (about 2 GB, plus the translator).
3. Install the free [LM Studio](https://lmstudio.ai/download) and open it once. It runs the translator.

| Your graphics card | Translator | Download | What to expect |
|---|---|---|---|
| 24 GB | Gemma 4 31B | 18.9 GB | The best translations |
| About 20 GB | Gemma 4 26B | 15.6 GB | Close to the best, and the fastest for its quality |
| 12 to 16 GB | Gemma 4 12B | 7.2 GB | Good, with more mistakes |
| 8 GB | Gemma 4 E4B | 6.1 GB | Easy to follow, but it can miss a joke or who is meant |
| 6 GB | Gemma 4 E2B | 4.3 GB | Only the gist: it can get meanings wrong |

**What it does**
- Opens PDF, CBZ, CBR, ZIP, 7z, EPUB, pictures and whole folders, many chapters at once
- Runs on your own PC, with local models through LM Studio. Online translators are optional and off by default
- Uses NVIDIA cards (CUDA) to find text, and has an editor, a reader, a glossary for each series, and CBZ and PNG export
- Carries on where it left off if it's closed or crashes

**What to expect**
- It's a machine translation. Names, jokes and sound effects can be wrong, so check pages before relying on them.
- The translators were tested on an RTX 4090, partly with most of its memory blocked to imitate 6, 8 and 12 GB cards. Real smaller cards are slower than that. AMD and Intel cards are suggested a translator too, but haven't been tried, and finding the text runs on the processor there.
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
- An NVIDIA card finds text about 50 times faster. Without one, finding, reading and erasing still work, but slowly.
- Nothing leaves the PC unless you turn on online translators or title lookup in Settings.
- Your library and Fukiyomi's own models are in the `Fukiyomi` folder in your user folder (`Manga Translator` if you started before version 1.2). To back up, copy `library.db` and `chapters` while the app is closed.
- If something goes wrong, details are in `engine.log` in that folder.

## Running it from source
You need Windows, Python 3.14, Node.js and LM Studio.
- Python parts: `engine/requirements.txt`. Interface: `npm install` and `npx vite build` in `app`.
- Models: the app downloads them when it first opens. The exact files are in `engine/mangatl/parts.json`.
- 7-Zip (`7z.exe`, `7z.dll`) goes in `tools/7zip`. To build the installer: `npm run installer` in `app`.
- Tests need no models: `python -m pytest`.

## Licence
[MIT](LICENSE). Parts made by others, including the fonts and AI models, keep their own licences: see [NOTICE.md](NOTICE.md).

Only translate manga you have the right to use.
