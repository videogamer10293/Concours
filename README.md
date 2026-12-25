# Concours

At a concours, judges look at real cars one by one and choose the best. This app does that with wallpapers.

It shows you car wallpapers from several websites a page at a time. You approve the ones you like, and each approved wallpaper is downloaded into one folder that your desktop's own slideshow can shuffle.

Very white backgrounds are set aside for you. You can add filters of your own. Obvious 3D renders, art and pictures without a car can be set aside too, if you let the app add an AI model that runs on your own computer. That part is optional.

## Start it

**Windows, without Python or installing anything:** download the file ending in `-portable.zip` from the [latest release](https://github.com/videogamer10293/car-wallpaper-downloader/releases/latest). Unpack the whole zip file, for example into Documents, and open `Concours.exe` there. Windows may warn about an unknown publisher, because the app is not signed. If so, choose More info and then Run anyway.

The app keeps your choices, settings and thumbnails in a folder named `data` beside it.

- **Move it:** close the app and move the whole folder, also to another computer. The screen's resolution in Settings comes along, so check it there.
- **Update it:** close the app, open the new zip file, and drag its `Concours` folder to where yours is. Choose to replace the files. Do not delete the old folder first, because your choices are in it.
- **Update from version 0.11 or earlier:** the app was called Car wallpaper picker then. Close it, and unpack the new zip file so that the `Concours` folder is beside your `Car wallpaper picker` folder. When you open Concours, it takes over your choices, and you can delete the old folder.
- **Remove it:** delete the folder. Your approved wallpapers stay, unless you chose to keep them inside it.

**Windows, with an installer:** the file ending in `-setup.exe` installs the app for you alone, without administrator rights, and adds it to the Start menu as **Concours - car wallpapers**. To update, open the newer setup file. That also works from an earlier version that was called Car wallpaper picker. To remove the app, use Settings > Apps in Windows. The installed app keeps your choices apart from the program, in `%LOCALAPPDATA%\Concours`, and they stay when you remove it. The model is removed. To take them to the portable version, copy the `data` folder from there.

**From this folder:** you need [Python](https://www.python.org/downloads/) 3.9 or newer.

On Windows, double-click `start.bat`. The first start sets everything up in a terminal, which takes about a minute, and then opens the app in its own window. It also adds a **Concours** shortcut to this folder. Use that from then on, and no terminal appears. You can copy the shortcut to your desktop. If you move this folder, run `start.bat` once more to renew it.

Close the window to stop the app, including the model. Approved wallpapers that were not saved yet are saved the next time you open it.

The window uses Microsoft Edge WebView2, which most Windows 10 and 11 computers already have. If it is missing, the app offers to add it, and the installer does so by itself. Either way it needs the internet once. If you prefer your browser, run `.\start.bat --browser` in a terminal.

On macOS and Linux this should work, but has only been tested on Windows 10.

```
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m wallpaper_picker
```

If no window can be opened there, the app uses your browser.

## Choose websites

| Website | What it has |
| --- | --- |
| [wsupercars](https://www.wsupercars.com) | Wallpapers by car, mostly the manufacturers' own pictures |
| [Supercars.net](https://www.supercars.net) | Photo galleries: new cars, cars for sale, races and historic motorsport |
| [Wallhaven](https://wallhaven.cc) | Wallpapers added by its users: photos, but also art and game pictures |
| [Alpha Coders](https://alphacoders.com) | The same kind of mix. It needs a key, see below |

The boxes at the top of the page say which websites you see. Each tab remembers its own choice, so you can review wallpapers from one website and look through the approved ones from all of them. A website that is not ticked in **Review** is not contacted, except to save a wallpaper that you approved. With several ticked, the page takes turns between them.

- **Wallhaven and Alpha Coders** are asked only for wallpapers that are at least as large as your screen, so check the resolution in **Settings**. Their pictures come one by one and not by car.
- **Supercars.net** often has 1920 or 2560 pixels wide pictures and no larger ones. Those under 1400 are left out, and so are galleries for its paying members. Its motorsport galleries can also show drivers, crowds and details.
- **Alpha Coders** only answers apps with a key. Make a free account there, [get a personal key](https://api.alphacoders.com/), and enter it in **Settings**. It stays in the `data` folder and is sent to Alpha Coders only.

## Choose wallpapers

You first see one photo of each car or gallery. A number such as **+5** next to its name says how many more there are.

- **Approve or reject it**, and the other photos of that car follow. Rejecting one photo does not mean that you dislike the car.
- **Skip the car** or gallery, and its other photos are never shown, and those that are not loaded yet never will be. It is the fastest way through cars you do not care for, and the easiest on the website. Anything you had approved of that car stays.

| Key | What it does |
| --- | --- |
| `A` | Approve and save |
| `X` | Reject |
| `S` | Skip this car or gallery: reject the photo and show no others of it |
| `Space` | Open the full-screen view, which shows one wallpaper at a time |
| `N` | Reject every photo you did not decide about on this page, and go to the next one |
| `Shift`+`S` | Skip every car you did not decide about on this page, and go to the next one |
| `U` | Undo, as many times as you like until you close the page |
| Arrow keys | Move around |
| `F11` | Full screen on or off (in the app's own window) |

The full-screen view works like a card file. The wallpaper to decide about is in the middle at four times the area of a thumbnail, the one before it is above with your decision, and the next two are below. On smaller screens only one is below. The arrow keys do more there:

| Key | What it does |
| --- | --- |
| `↑` | Approve and go to the next one |
| `↓` | Reject and go to the next one |
| `→` | Skip the car or gallery and go to the next one |
| `←` | Go back. This changes nothing by itself: the earlier choice is shown, and stays until you press `↑` or `↓` |
| `Space` | Show the picture that would be downloaded, as large as the screen allows, until you decide about it. `Space` or `Esc` goes back without deciding |
| `Esc` | Close the full-screen view |

After going back, `→` goes forward again through what you already decided, without changing it. It skips only a wallpaper that you have not decided about, and holding the key down never skips. In **Approved** and **Rejected** it always just goes forward.

`A`, `X` and `U` work there too. You never have to wait for the movement to finish, and it carries on past the end of the page. You can also click a thumbnail to go to it. The size in the corner of a thumbnail is that of the picture that would be downloaded, and it is yellow if that is smaller than your screen. When more photos of a car arrive, they join the row behind the ones you can already see. `S`, `N` and `Shift`+`S` only work on the page itself.

You can also use the mouse.

- **Review** starts with the cars you are already deciding about, and then has the newest first. Pick a brand to see only that one. The list is the one of wsupercars, where a Ferrari tuned by Novitec is under Novitec, and Formula 1 cars are under Formula 1. The other websites are searched for the brand's name.
- The bar at the top shows how far the filters are. They keep 24 wallpapers ready for you, or up to 60 when you decide quickly, and then rest, so the numbers stop going up until you decide about some more.
- **Probably not** is where the filters put wallpapers. Nothing is thrown away, so look here if you think something is missing.
- **Approved** and **Rejected** let you change your mind. A skipped car is under **Rejected**: approve or reject its photo there, and the others follow after all. Removing an approved wallpaper also deletes the file that the app saved. The app never changes or deletes files that were in the folder before.

The app saves the version that suits your screen best: sharp enough first, then the least cropped. If you would rather always have the most pixels, tick **Always download the highest resolution available** in Settings. The largest size on wsupercars is 3840 × 2160, and not every wallpaper has it. Wallhaven and Alpha Coders have one size of each wallpaper, which can be larger. A size shown in yellow means that even the best version is smaller than your screen, so it will look a little soft. You can change the folder in **Settings**, and choose your screen's resolution there or enter another one. That is greyed out while the highest resolution is always downloaded, because it makes no difference to the download then. The folder is `Car Wallpapers` in your Pictures folder unless you change it. You can also keep it inside the app's own folder. Then it moves along with the app, so point your slideshow at it again after a move.

## Use the folder as a slideshow

- **Windows:** in Settings > Personalization > Background, choose Slideshow, browse to the folder and turn on shuffle. ([Microsoft's guide](https://support.microsoft.com/topic/4a33c533-b71e-447e-b021-a27df2678938))
- **macOS:** in System Settings > Wallpaper, add the folder and turn on Auto-Rotate. ([Apple's guide](https://support.apple.com/guide/mac-help/mchlp1103/mac))
- **KDE Plasma:** right-click the desktop, open its wallpaper settings, choose Slideshow as the wallpaper type and add the folder.
- **GNOME:** there is no built-in slideshow, but an app such as Variety can rotate a folder.

New wallpapers join the slideshow as you approve them. They all go straight into the one folder, because the Windows 10 slideshow ignores subfolders.

## Duplicates

You should never have to decide about the same photo twice. Each new thumbnail is compared with all earlier ones, on your computer. If it is the same photo, in another size, crop or brightness, it goes to **Probably not** and says what you decided about the first one.

This was measured on 479 thumbnails. None of the 114,000 pairs of different photos were confused, not even the same car in the same studio with its doors open and closed. Of the copies that were made smaller, cropped, zoomed or brightened, over 99% were recognised. A copy with a solid mark pasted into a corner was recognised in a little over half of the cases, and a very wide crop (21:9) almost never. Those are shown again, because hiding a photo you have never seen would be worse.

This also works between websites. Every photo has an ID that starts with the website it is from, such as `wsupercars:Ferrari/2026-Ferrari-CZ26-001`.

## The filters

They look only at the small thumbnail that the page shows you anyway. The first two work for every website. They were checked on 165 wallpapers from wsupercars that had been labelled by eye. Three newer models (Qwen3.5-9B, Gemma 4 12B and Qwen3.8-27B) were tried on the same wallpapers and did worse than the one suggested below.

| Filter | At the start | Caught | Set aside by mistake |
| --- | --- | --- | --- |
| Very white backgrounds | On | 14 of 16 | 1 of 149 others |
| Obvious renders | Off, needs a model | 14 of 15 | 3 of 114 clear photos |

Some manufacturer pictures are so polished that nobody can tell from a thumbnail whether they are photos. Expect the render filter to guess on those.

**Hide art and pictures without a car** is for Wallhaven and Alpha Coders, and uses the same model. It asks two questions about each picture: is a real car the main subject, and is it art or a game picture rather than a photo? It was checked on 375 thumbnails from Wallhaven that had been labelled by eye, 140 of them picked because they are difficult:

| Picture | Set aside |
| --- | --- |
| Art and game pictures | 51 of 58 |
| Toy and model cars | 19 of 21 |
| Other pictures without a car | 6 of 7 |
| Photos of cars | 27 of 242, most of which look like renders or game pictures up close |

It is on from the start if you have the model. Without a model you see everything these two websites have under cars, apart from what their own tags give away as art, so you may prefer to untick them.

### Your own filters

Choose **Your filters** under **Review** to add your own. Each one hides what matches, or shows only what matches:

- **Titles with** certain words, such as `SUV, concept`. Commas separate several words, and only whole words count. This needs no model. Wallpapers that it hides are not even downloaded, so only those that were already loaded appear under **Probably not**. Pictures from Wallhaven only have a number as their title.
- **Pictures that show** what you describe, such as `people` or `the inside of a car`. This needs the model. Describe something that is plain to see: in a trial, `the inside of a car` and `the car from behind` found mostly the right pictures, but `a race car` also caught ordinary sports cars.

You can turn a filter off without removing it. The model's answers are kept, so turning it on again is instant.

### Set up the model (optional)

Open **AI model**, next to **Settings**, and choose **Download and set up**. The app downloads 6.2 GB, checks the files, tries the model, and turns on the filters for renders and art. You can pause the download, or close the app and continue another time. **Remove the model** on the same page deletes it all again.

It needs a graphics card from NVIDIA, AMD or Intel with about 7 GB of free memory, so usually an 8 GB card or better. The app looks at the card after a small download of 31 MB, and warns you before the large one if it seems too weak. You can go on anyway, but without a graphics card the model took 5 minutes to set up and 20 seconds for each question on one of GitHub's machines.

| What | From | License |
| --- | --- | --- |
| [Qwen3-VL-8B-Instruct](https://huggingface.co/Qwen/Qwen3-VL-8B-Instruct-GGUF), the model | Hugging Face | Apache 2.0 |
| [llama.cpp](https://github.com/ggml-org/llama.cpp), the program that runs it | GitHub | MIT |

The app only uses the exact files it was tried with, and compares their SHA-256 checksums. On macOS and Linux, install llama.cpp yourself first (`brew install llama.cpp`), and the app downloads the model.

The model takes up to 30 seconds to start and then answers about 5 to 15 questions a second. It leaves the graphics card's memory after 5 minutes without work, and stops when no filter needs it or you close the app. If you already run a `llama-server` with a vision model on port 8089, the app uses that one instead.

**With an NVIDIA card** the CUDA version of llama.cpp is about twice as fast: 13 instead of 6 pictures a second in a comparison on an RTX 5070 Ti, with the same verdict for 118 of 120 pictures. To use it, unpack the CUDA version from [its releases](https://github.com/ggml-org/llama.cpp/releases), with the matching `cudart` file, into a folder named `llama.cpp` in the `model` folder. The `model` folder is next to `Concours.exe`, or in `%LOCALAPPDATA%\Concours` if you used the installer.

## How it treats the websites

- Each thumbnail is downloaded once. The same copy is used for the filters, the page and the cards of the full-screen view.
- It loads one photo of each car or gallery first, and the others only if you do not skip it.
- It loads 24 to 60 wallpapers ahead of you, depending on how quickly you decide, and then waits. It never goes through a whole website by itself.
- It makes one request at a time, with a pause after each. Wallhaven and Alpha Coders say how many requests they allow in a minute, and it stays below that.
- A full-size file is downloaded only when you approve a wallpaper, or press `Space` to look at it. If you do both, it is downloaded once.
- It follows each website's `robots.txt`, takes a break when a website asks for one, and leaves it alone for an hour if it refuses a request. The other websites carry on.
- Some of the websites do not allow their content to be used for training AI. The model here is used as it is, and nothing is trained on the pictures or on your choices.

The pictures belong to their makers. Keep the ones you save for your own desktop, and do not publish them.

## Your data

The `data` folder (beside the app, or `%LOCALAPPDATA%\Concours\data` if you used the installer) holds your choices, your settings, the thumbnails and `app.log`, where errors are written. Delete it to start over. Approved wallpapers stay in their own folder. When a new version changes how the library is stored, it first keeps a copy named `library-before-upgrade.db`.

`.\start.bat --help` lists a few options, such as using another port.

## Run the tests

```
.venv\Scripts\python -m unittest
```

The tests need Python 3.11 or newer. They use stand-ins for the websites and never contact the real ones.

`tests/check_portable.ps1` and `tests/check_installer.ps1` check the finished packages on Windows: they open, move, update and remove the app. `tests/check_rename.ps1` checks that an update from before the app was called Concours keeps the choices. See the top of each file. `tests/check_model.ps1` checks the setup of the model, and is only for GitHub's machines.

## Make a release

Every version with a main new feature gets a package.

1. Raise `__version__` in `wallpaper_picker/__init__.py`, run the tests and commit.
2. Push, and run `gh workflow run package.yml`, with `-f model=true` if the setup of the model changed. On fresh Windows machines at GitHub, it runs the tests, makes the zip file and the installer, and then checks both. Two of the machines are Windows Server and one is Windows 11 on ARM. It takes some minutes of the account's GitHub Actions allowance.
3. When it has passed, get the two files with `gh run download <run> -n packages`, tag the commit `v<version>`, push the tag and add both files to a GitHub release.

To make them on your own computer instead, run `python -m pip install -r requirements.txt pyinstaller` once, in an environment of its own, and then `python package.py`. The files appear in `dist`.

## Credits

The window is made with [pywebview](https://pywebview.flowrl.com) (BSD license).

The idea of reading wsupercars through its own listing comes from [wsupercars-downloader](https://github.com/AlexFigas/wsupercars-downloader) by AlexFigas (MIT license).
