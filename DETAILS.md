# Details

How well the filters work, what the AI model is, and how to run Concours without the packages. To just use the app, the [README](README.md) is enough.

## How well the filters work

The filters look only at the small preview that the page shows anyway.

### White backgrounds and renders

Checked on 165 wallpapers from wsupercars that had been labelled by eye.

| Filter | Needs the model | Caught | Set aside by mistake |
| --- | --- | --- | --- |
| Very white backgrounds | No | 14 of 16 | 1 of 149 others |
| Obvious renders | Yes | 14 of 15 | 3 of 114 clear photos |

Some manufacturer pictures are so polished that nobody can tell from a preview whether they are photos. The render filter guesses on those, and they are not in the table.

### Art and pictures without a car

This filter is for Wallhaven and Alpha Coders. The model answers two questions about each picture: is a real car the main subject, and is it art or a game picture rather than a photo? Checked on 375 previews from Wallhaven that had been labelled by eye, 140 of them picked because they are difficult.

| Picture | Set aside |
| --- | --- |
| Art and game pictures | 51 of 58 |
| Toy and model cars | 19 of 21 |
| Other pictures without a car | 6 of 7 |
| Photos of cars | 27 of 242, most of which look like renders or game pictures up close |

### Your own filters

A filter for what a picture shows works best with something that is plain to see. In a trial, `the inside of a car` and `the car from behind` found mostly the right pictures, but `a race car` also caught ordinary sports cars.

In a filter for titles, commas separate several words, and only whole words count. Pictures from Wallhaven only have a number as their title.

### Recognising the same photo

Each new preview is compared with all earlier ones and with the pictures in your folders, on your computer. Two pictures that look alike are first laid over each other as exactly as possible, because websites cut off different edges. Then they are compared part by part. This was checked on 2,864 previews from four websites:

- None of the 4.1 million pairs of different photos were confused, not even the same car in the same studio with its doors open and closed, or other cars on the same piece of track.
- 106 pairs of copies were recognised. An earlier version found 79 of them.
- Of 300 previews that were made smaller, zoomed by 10%, brightened by 20%, or cropped around the middle to 16:9 or 21:9, 98 to 100% were recognised. With a tenth cut off one side it was 98%.
- When 16:9 was cut from the very top or bottom, about half were recognised, and with a tenth cut off two sides 39%. Copies with a solid mark pasted into a corner are almost never recognised. Those are shown again, because hiding a photo you have never seen would be worse.

Clear copies are rejected by the app. That is when the part that differs most stays below 60% of the limit, which was so for 103 of the 106 pairs. The most alike different photos were at 134%. The others go to **Probably not**. What the app rejects does not count as your decision: not in the statistics, not for **Likeliest first**, and it does not bring up the other photos of that car.

After an update from version 0.15.0 or earlier, the photos you have not decided about are compared again. That needs nothing from the websites, and takes a minute or two for 500 photos.

In your own folders, pictures less than 800 pixels wide are left out, and so are files that are only in the cloud, such as in OneDrive.

## Likeliest first

This only counts your own decisions, and needs no AI. It starts after 30 decisions with at least 3 approvals, and is worked out again every 10 decisions.

Each brand and each website is compared with how often you approve wallpapers in general. A brand with few decisions counts as close to average. A favourite brand gets up to 4 times the usual chance to come early, and a favourite website up to 2 times. The order is a draw with those chances, so you do not get one brand in a row, and the others still turn up.

## The part that fits the screen

When a picture has another shape than the screen, the **Fill** setting of Windows cuts off the sides equally. From a tall picture it cuts one third of the excess at the top and two thirds at the bottom. This was measured on Windows Server 2022 and 2025, which have the desktops of Windows 10 and 11, and it is what the app shows.

If a picture does not fit the screen, the app looks for the car and saves the part with the car in the middle, unless you choose another part. That copy has the shape of your screen, and `-cut` in its name. JPEG pictures are saved again with a quality of 95 for that. If no car is found, or centering is turned off in **Settings**, the file is saved as the website has it.

While you have not checked the framing of such a wallpaper, the app keeps the whole picture in its data folder. So when you choose another part under **Framing**, it does not have to be downloaded again. Once you have checked it, the whole picture is deleted at the next start of the app.

The car is found by [YOLOX-Tiny](https://github.com/Megvii-BaseDetection/YOLOX) (Apache 2.0), a small ready-made detector that comes with the app and runs with [ONNX Runtime](https://onnxruntime.ai) (MIT). It needs no graphics card, sends nothing anywhere, and is separate from the optional AI model. A picture takes it a few hundredths of a second. Its weights are stored as 16-bit numbers here to halve the download, which made no difference to how many cars it found.

This was tried on 490 previews that are taller than 16:9. A larger version of the same detector, YOLOX-S, served as the reference. It was sure of a car in 337 of them, and in 309 of those the whole car fits a 16:9 screen:

| Part that shows | A piece of the car is cut off |
| --- | --- |
| Where Windows puts it | 32 of 309 |
| With the car centered by the app | 7 of 309 |

In 3 of the 309, centering cut off more of the car than Windows would have, because the detector picked another car or missed a part of it.

## The AI model

| What | From | License |
| --- | --- | --- |
| [Qwen3-VL-8B-Instruct](https://huggingface.co/Qwen/Qwen3-VL-8B-Instruct-GGUF), the model | Hugging Face | Apache 2.0 |
| [llama.cpp](https://github.com/ggml-org/llama.cpp), the program that runs it | GitHub | MIT |

The app downloads only the exact files it was tried with, and compares their SHA-256 checksums. Qwen3.5-9B, Gemma 4 12B and Qwen3.8-27B were tried on the same 165 wallpapers and did worse.

**Speed.** The model takes up to 30 seconds to start, and then answers about 5 to 15 questions a second on a graphics card. Without one, it took 5 minutes to set up and 20 seconds for each question on one of GitHub's machines.

**Memory.** It leaves the graphics card's memory after 5 minutes without work, and stops when no filter needs it or you close the app. **Unload model** at the top right stops it at once. It then stays unloaded until you press **Load model**, switch on a filter that needs it, or open the app again. The button is not there if the app uses your own server (see below), because only you can stop that one.

**Faster on NVIDIA cards.** The CUDA version of llama.cpp is about twice as fast: 13 instead of 6 pictures a second on an RTX 5070 Ti, with the same verdict for 118 of 120 pictures. Unpack it from [its releases](https://github.com/ggml-org/llama.cpp/releases), with the matching `cudart` file, into a folder named `llama.cpp` in the `model` folder. That folder is beside `Concours.exe`, or in `%LOCALAPPDATA%\Concours` if you used the installer.

**Your own server.** If a `llama-server` with a vision model already runs on port 8089, the app uses that one.

## How it loads from the websites

- It makes one request at a time to each website, with a pause after each: a quarter of a second, or for the small previews at most about three a second. It stays below the limits that Wallhaven and Alpha Coders state.
- It loads one preview of each car or gallery first, each only once, and the others only if you do not skip it. When you look at one photo at a time, it also gets the first four photos of that car and of the next four cars ready, and up to ten of the next two. The websites take turns on the page, so while you go through a gallery of one, the others have time for theirs.
- It keeps 24 to 60 wallpapers ready, depending on how quickly you decide, and then waits.
- It downloads a full picture only when you approve it or press `Space` to look at it, and only once if you do both.
- It tells each website its name, its version and the address of this project, and nothing about you.
- It follows each website's `robots.txt`, takes a break when a website asks for one, and leaves it alone for an hour if it refuses a request.
- A website that is not ticked in **Review** is not contacted, except to save a wallpaper that you approved.

**When a website changes.** If the app no longer understands a website's lists, or ten cars in a row on wsupercars or thirty posts on Supercars.net have no picture at all, it stops reading that website's lists for six hours and says so. What it could not read does not count as read, so nothing is missed after an update. Previews and pictures that it knows already are still loaded. If five previews in a row are gone, it leaves the website alone for an hour and tries those again after the next start. For comparison: among 390 cars and posts of these two websites, at most 4 in a row had no photos, and none of 2,864 previews was gone.

When it opens, and every three hours while it is open, the app also asks GitHub for the number of its newest version. It sends nothing about you or your choices. You can turn this off in **Settings**.

When you press **Update**, it downloads that version from the project's releases on GitHub, and compares it with the SHA-256 checksum that GitHub gives for it. A file that differs is deleted and not used. The installed app then runs the new installer. The portable app replaces only its own program files, and puts the old ones back if that fails. `data`, `model` and everything else in its folder are left alone.

Wallhaven and Alpha Coders are asked only for wallpapers at least as large as your screen. Supercars.net often has pictures 1920 or 2560 pixels wide and no larger ones. Those under 1400 are left out, and so are galleries for its paying members.

## Security

- The app's page is only served to your own computer. Requests from other websites in your browser are refused.
- Only JPEG, PNG and WebP pictures are opened, and BMP in your own folders. A preview may be 10 MB at most, and a picture 100 MB.
- Pictures and lists are only taken from the website's own addresses, over a secure connection. A click on a title only opens a page of that website.
- The packages are made by GitHub from the public code, with exactly the versions in [requirements-packages.txt](requirements-packages.txt). They are not signed.

To report a problem, see [SECURITY.md](SECURITY.md).

## Files in the data folder

`library.db` holds your choices and settings, `thumbs` the previews, `originals` the whole pictures of wallpapers whose framing you have not checked yet, and `app.log` when the app was started and any errors. **Show the error log…** in **Settings** shows the end of it, without your user name. When a new version changes how the library is stored, it first keeps a copy named `library-before-upgrade.db`.

A backup is a zip file with the library and the previews. When you restore one, the app keeps what was there as `library-before-restore.db` and `thumbs-before-restore`, until you restore another one. A backup that turns out to be damaged at that point is kept as `restore-failed.zip`, and your library stays as it was.

## Run it without the packages

You need [Python](https://www.python.org/downloads/) 3.9 or newer and a copy of this project.

**Windows:** double-click `start.bat`. The first start takes about a minute and adds a **Concours** shortcut to the folder, which opens the app without a terminal from then on. If you move the folder, run `start.bat` once more. `.\start.bat --browser` uses your browser instead of the app's own window, and `.\start.bat --help` lists the other options.

**macOS and Linux:** this should work, but has not been tested.

```
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m wallpaper_picker
```

If no window can be opened, the app uses your browser. For the AI model, install llama.cpp yourself first (`brew install llama.cpp`), and the app downloads the model.

**Tests:** `.venv\Scripts\python -m unittest`, with Python 3.11 or newer. They use stand-ins for the websites and never contact the real ones. The scripts `tests/check_*.ps1` try the finished packages, and the top of each says how.

The window is made with [pywebview](https://pywebview.flowrl.com) (BSD license).
