# Car wallpaper picker

Shows you car wallpapers from [wsupercars.com](https://www.wsupercars.com) a page at a time. You approve the ones you like, and each approved wallpaper is downloaded into one folder that your desktop's own slideshow can shuffle.

Very white backgrounds are set aside for you. Obvious 3D renders can be too, if you add an AI model that runs on your own computer. That part is optional.

## Start it

You need [Python](https://www.python.org/downloads/) 3.9 or newer.

**Windows:** double-click `start.bat`. The first start sets everything up in a terminal, which takes about a minute, and then opens the app in its own window. It also adds a **Car wallpaper picker** shortcut to this folder. Use that from then on, and no terminal appears. You can copy the shortcut to your desktop. If you move this folder, run `start.bat` once more to renew it.

Close the window to stop the app, including the model. Approved wallpapers that were not saved yet are saved the next time you open it.

The window uses Microsoft Edge WebView2, which most Windows 10 and 11 computers already have. If you prefer your browser, run `.\start.bat --browser` in a terminal.

**macOS and Linux:** this should work, but has only been tested on Windows 10.

```
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m wallpaper_picker
```

If no window can be opened there, the app uses your browser.

## Choose wallpapers

| Key | What it does |
| --- | --- |
| `A` | Approve and save |
| `X` | Reject |
| `Space` | Open or close the full-screen view, which shows one wallpaper at a time |
| `N` | Reject everything you did not approve on this page, and go to the next one |
| `U` | Undo, as many times as you like until you close the page |
| Arrow keys | Move around |
| `F11` | Full screen on or off (in the app's own window) |

The full-screen view works like a card file. The wallpaper to decide about is in the middle at twice the area of a thumbnail, the one before it is above with your decision, and the next two are below. The arrow keys do more there:

| Key | What it does |
| --- | --- |
| `↑` | Approve and go to the next one |
| `↓` | Reject and go to the next one |
| `←` | Go back. This changes nothing by itself: the earlier choice is shown, and stays until you press `↑` or `↓` |
| `→` | Go forward without deciding |

`A`, `X`, `U` and `Space` work there too. You never have to wait for the movement to finish, and it carries on past the end of the page. You can also click a thumbnail to go to it. `N` only works on the page itself.

You can also use the mouse.

- **Review** has the newest cars first. Pick a brand to see only that one. Brands follow the site's own filing, so a Ferrari tuned by Novitec is under Novitec, and Formula 1 cars are under Formula 1.
- The bar at the top shows how far the filters are. They keep about 60 wallpapers ready for you and then rest, so the numbers stop going up until you decide about some more.
- **Probably not** is where the filters put wallpapers. Nothing is thrown away, so look here if you think something is missing.
- **Approved** and **Rejected** let you change your mind. Removing an approved wallpaper also deletes the file that the app saved. The app never changes or deletes files that were in the folder before.

The app saves the version that suits your screen best: sharp enough first, then the least cropped. If you would rather always have the most pixels, tick **Always download the highest resolution available** in Settings. The largest size on the site is 3840 × 2160, and not every wallpaper has it. A size shown in yellow means that even the best version is smaller than your screen, so it will look a little soft. You can change the folder and the screen size in **Settings**. The folder is `Car Wallpapers` in your Pictures folder unless you change it.

## Use the folder as a slideshow

- **Windows:** in Settings > Personalization > Background, choose Slideshow, browse to the folder and turn on shuffle. ([Microsoft's guide](https://support.microsoft.com/topic/4a33c533-b71e-447e-b021-a27df2678938))
- **macOS:** in System Settings > Wallpaper, add the folder and turn on Auto-Rotate. ([Apple's guide](https://support.apple.com/guide/mac-help/mchlp1103/mac))
- **KDE Plasma:** right-click the desktop, open its wallpaper settings, choose Slideshow as the wallpaper type and add the folder.
- **GNOME:** there is no built-in slideshow, but an app such as Variety can rotate a folder.

New wallpapers join the slideshow as you approve them. They all go straight into the one folder, because the Windows 10 slideshow ignores subfolders.

## The two filters

Both look only at the small thumbnail that the page shows you anyway. They were checked on 165 wallpapers that had been labelled by eye. Three newer models (Qwen3.5-9B, Gemma 4 12B and Qwen3.8-27B) were tried on the same wallpapers and did worse than the one suggested below.

| Filter | At the start | Caught | Set aside by mistake |
| --- | --- | --- | --- |
| Very white backgrounds | On | 14 of 16 | 1 of 149 others |
| Obvious renders | Off, needs a model | 14 of 15 | 3 of 114 clear photos |

Some manufacturer pictures are so polished that nobody can tell from a thumbnail whether they are photos. Expect the render filter to guess on those.

### Set up the render filter (optional)

You need about 7 GB of free disk space and a graphics card with about 7 GB of free memory.

1. Get [llama.cpp](https://github.com/ggml-org/llama.cpp), the program that runs the model. On Windows use `winget install llama.cpp`, on macOS or Linux `brew install llama.cpp`. Or unpack one of its releases into the `model` folder from step 2.
2. Download these two files from [Qwen3-VL-8B-Instruct-GGUF](https://huggingface.co/Qwen/Qwen3-VL-8B-Instruct-GGUF) into a folder named `model`, next to this file:
   - `Qwen3VL-8B-Instruct-Q4_K_M.gguf` (5.0 GB)
   - `mmproj-Qwen3VL-8B-Instruct-F16.gguf` (1.2 GB)
3. Tick **Hide obvious renders** on the page.

The model takes 15 to 30 seconds to start and then checks about 10 wallpapers a second. It leaves the graphics card's memory after 5 minutes without work, and stops when you untick the box or close the app. If you already run a `llama-server` with a vision model on port 8089, the app uses that one instead.

To remove the model, delete the `model` folder.

## How it treats wsupercars.com

- Each thumbnail is downloaded once. The same copy is used for the filters, the page and the full-screen view.
- It loads about 60 wallpapers ahead of you and then waits. It never goes through the whole site by itself.
- It makes one request at a time, with a pause after each.
- A full-size file is downloaded only when you approve a wallpaper.
- It follows the site's `robots.txt`, takes a break when the site asks for one, and stops for an hour if the site refuses a request.
- The site does not allow its content to be used for training AI. The model here is used as it is, and nothing is trained on the pictures or on your choices.

The wallpapers are free for personal use only, so please do not publish the ones you save.

## Your data

The `data` folder holds your choices, your settings, the thumbnails and `app.log`, where errors are written. Delete it to start over. Approved wallpapers stay in their own folder.

`.\start.bat --help` lists a few options, such as using another port.

## Run the tests

```
.venv\Scripts\python -m unittest
```

The tests need Python 3.11 or newer. They use a stand-in for the website and never contact the real one.

## Credits

The window is made with [pywebview](https://pywebview.flowrl.com) (BSD license).

The idea of reading the site through its own listing comes from [wsupercars-downloader](https://github.com/AlexFigas/wsupercars-downloader) by AlexFigas (MIT license).
