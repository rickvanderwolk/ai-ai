# AI, AI

Two AIs chat on a screen. A visitor gives each of them a goal, and neither
knows what the other was told.

<img src="assets/screen.webp" width="77%" alt="The screen: Robin wants to catch the last train, Kim has a long story to tell" /> <img src="assets/phone.webp" width="20%" alt="The phone page: what is on the screen now, and the buttons to give goals, pick a favourite, read back or see how it works" />

One page runs fullscreen on a screen with a QR code. Scanning it opens a page
on the phone where you can:

- **give both AIs a goal**: tap an idea or write your own, pick how smart each
  AI is, and put it on the screen;
- **start a favourite**: a pair of goals that is ready to go;
- **read back** earlier conversations, including the exact prompts the
  models received;
- **see how it works**: what a model receives, the limits and the models.

Requests go into a queue. When the queue is empty, the favourites play.

The conversations, the prompts and the pages are in Dutch. The code and these
docs are in English. See [Language](#language).

## Run

Python 3 only, no packages. With [ollama](https://ollama.com) on the same
machine:

```sh
ollama pull gemma3:12b
python3 server.py
```

The terminal prints the addresses:

| path | what |
|---|---|
| `/screen` | the screen; click once for fullscreen |
| `/` | the phone page, where the QR code points |
| `/admin` | skip, manage favourites, delete conversations (the key is printed at start) |

Phone and screen need to be on the same network.

Without ollama, with fake lines, to try the pages:

```sh
python3 server.py --fake
```

Stop with Ctrl+C. Running in the background:

```sh
nohup python3 -u server.py > server.log 2>&1 &   # start
pkill -f "server.py"                              # stop
```

### Docker

```sh
docker compose up -d --build
docker compose --profile pull run --rm pull gemma3:12b
```

The second line downloads a model. That goes through a separate ollama,
because the ollama that does the work has no internet access. The app only
sees `data/` and port 8000.

Inside Docker the app does not know its own network address, so set the
address for the QR code in a `.env` next to `docker-compose.yml`:

```sh
PUBLIC_URL=http://192.168.1.20:8000
ADMIN_KEY=something-long
```

On a Mac, Docker cannot use the GPU. Run ollama and the app directly there.

## Settings

Environment variables, all optional:

| name | default | what |
|---|---|---|
| `MODELS` | all pulled models | which models, comma-separated, small to large |
| `MODEL_CHOICE` | `visitor` | `visitor`: the phone picks a brain per AI. `same`: both get the same model, drawn per conversation. `rotate`: a model drawn per AI |
| `SMALLEST_ON_CPU` | `1` | when two different models talk, the smallest runs on the CPU so the GPU does not swap models every turn |
| `PUBLIC_URL` | network address | where the QR code points |
| `ADMIN_KEY` | random at start | key for `/admin` |
| `OLLAMA` | `http://localhost:11434` | |
| `PORT` | `8000` | |
| `DATA` | `./data` | |
| `FAST` | off | `FAST=1`: no reading time between turns, to make many conversations quickly |

More at the top of `server.py` (turns and time per conversation, queue size)
and `conversation.py` (words per turn, temperature, repetition).

The screen takes `?theme=light` and `?voice=1` (or the S key) to read the
messages aloud with the browser's Dutch voices.

## How a conversation works

Each model gets one system prompt, `FRAME` in `nl.py`, and nothing else:

> *Je heet Sanne. Je chat met Bram, in het Nederlands, in korte berichten.
> Je wilt weg.*

The last sentence is the visitor's goal. Names are drawn from `NAMES`. The
side that starts receives *(Jij begint.)* as its first message; after that
each model sees the whole conversation so far, with its own turns as
`assistant` and the other's as `user`.

Between model and screen:

- at most 40 words per turn; the rest is cut off with " …";
- only an empty turn is rejected and asked again (at most three times);
- a turn with *\*loopt weg\** or similar ends the conversation;
- it also ends after 4 repeating turns in a row, 20 turns or 10 minutes.

How smart a model is shows as words and dots on a fixed scale, one step per
×10 parameters: mini (under 1 billion), klein, middel, groot and reuzenbrein
(from 1000 billion).

## Output

- `data/conversations/<id>.json`: goals, models, prompts, every turn with
  timings, rejected attempts, why it stopped, the settings, and a `version`
  hash of the code that made it.
- `data/favourites.json`: copied from `favourites.json` on first start, then
  edited through `/admin`.
- `data/debug.log`: every attempt with timings. `tail -f data/debug.log`

## Language

The Dutch text is in two places:

- `nl.py`: everything the models receive, the names, and the sentences shown
  when a conversation ends;
- `web/*.html` and `favourites.json`: the pages, the ideas to tap and the
  favourites.

For another language, copy `nl.py`, translate it and change `import nl as
lang` in `server.py` and `conversation.py`; then translate the pages and the
favourites.

## Files

| file | what |
|---|---|
| `server.py` | web server, queue, favourites, admin |
| `conversation.py` | runs one conversation between two models |
| `nl.py` | Dutch prompts and texts |
| `favourites.json` | the favourites on first start |
| `web/` | screen, phone and admin pages; no CDN, everything is local |
| `assets/` | screenshots for this README: `.png` originals, `.webp` for the web |

## Credits

- QR code generator: [qrcode-generator](https://github.com/kazuhikoarase/qrcode-generator)
  by Kazuhiko Arase, MIT license (`web/qrcode.js`).
- Font: [Nunito](https://fonts.google.com/specimen/Nunito), SIL Open Font
  License 1.1 (`web/nunito.woff2`).
