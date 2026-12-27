# Concours

At a concours, judges look at beautiful cars one by one and choose the best. With this app you do that with car wallpapers.

Concours shows you car photos from several websites. You approve the ones you like, and it saves them in one folder, in the best size for your screen. Press one button, and Windows shuffles them on your desktop.

![The Review tab of Concours: a page of cars, each with the buttons Approve, Reject and Skip car](docs/review.jpg)

- **Quick to use:** one key to approve, one to reject, one to skip a car.
- **Less to look through:** photos with a very white background are set aside for you, and you can hide brands or add filters of your own.
- **The car stays in view:** when a photo has another shape than your screen, the app keeps the part with the car in the middle.
- **Favourites first:** brands and websites you approve more often come up sooner.
- **No repeats:** the app recognises photos you have already judged, and wallpapers you already have.
- **Private:** your choices stay on your computer. There is no account and no advertising.

## Get it

You need Windows 10 or 11. Download one of these two files from the [latest release](https://github.com/videogamer10293/Concours/releases/latest):

| File | Best if |
| --- | --- |
| The one ending in `-portable.zip` | You do not want to install anything. Unpack the whole zip file, for example into Documents, and open **Concours** in the new folder. |
| The one ending in `-setup.exe` | You want the app in your Start menu. Open the file and follow the steps. |

Windows may warn about an unknown publisher, because the app is not signed. If it does, choose **More info** and then **Run anyway**.

The app's window needs Microsoft Edge WebView2, which most computers already have. If it is missing, the app offers to add it.

## Pick your first wallpapers

1. Open Concours, choose the websites that the photos should come from, and press **Start**. The first photos appear within a few seconds.
2. Press `Space` to see them one at a time.
3. Press `↑` to approve a photo, `↓` to reject it, or `→` to skip that car.

![One photo at a time: the one to decide about is large, with the one before above it and the next one below it](docs/one-at-a-time.jpg)

*The cars in these pictures are drawn. In the app you see photos.*

Approved wallpapers are saved in **Pictures > Car Wallpapers**, unless you choose another folder at the start or later in **Settings**.

You first see one photo of each car. If you approve or reject it, the other photos of that car follow. When you look at one photo at a time, no new car comes up until you have decided about all of them. If you skip the car, you see no more of it.

Changed your mind? Press `U` to undo, or open the **Approved** or **Rejected** tab and choose again.

## Make it your slideshow

Open the **Approved** tab, choose **Slideshow…**, pick how often the picture should change, and start it. This replaces your current background on every screen.

Windows does the shuffling, so Concours does not have to stay open. New wallpapers join as you approve them. To stop, choose another background in Windows Settings > Personalization > Background.

## Choose the part that shows

Some photos are taller or wider than your screen, so a part has to be cut off. Concours looks for the car and keeps it in the middle, or as close to the middle as the photo allows. The previews already show that part.

Press `Space` on a photo to see the real picture, with the part that will not show darkened. If you want another part, drag the picture, or press `Shift` and an arrow key. Then approve it, and Concours saves the part you chose.

Now and then the app picks the wrong car, or finds none, as with some interiors and unusual race cars. If it finds none, Windows decides what is cut off. In a close-up, the car can be too large to fit at all. To only see photos that fit most screens, turn on **Only 16:9**. To leave every photo whole, untick **Center the car when a photo does not fit your screen** in **Settings**.

**Check it later.** If you approve such a photo without looking at the real picture first, it also appears in the **Framing** tab. There you see the part that Concours suggests for each one:

- If they all look good, choose the button above them, which says so.
- To check one, open it. Press `↑` if it looks good, drag it or press `Shift` and an arrow key to choose another part, or press `→` to leave it for later.

Wallpapers you approved with an earlier version are there too, if they do not fit your screen. They change only when you confirm them.

## See more of what you like

**Websites.** Tick the ones you want at the top of the page. Each tab remembers its own choice.

| Website | What to expect |
| --- | --- |
| [wsupercars](https://www.wsupercars.com) | Wallpapers of new and rare cars, mostly the manufacturers' own pictures |
| [Supercars.net](https://www.supercars.net) | Photo galleries of new cars, cars for sale and motorsport |
| [Wallhaven](https://wallhaven.cc) | Wallpapers added by its users: photos, but also art and game pictures |
| [Alpha Coders](https://alphacoders.com) | A similar mix. It needs a free [personal key](https://api.alphacoders.com/), which you enter in **Settings** |

**Likeliest first.** After about 30 decisions, cars of the brands and websites you approve more often start to come first. The others still turn up in between, and nothing is hidden. Untick **Likeliest first** at the top of the page to see the newest cars first instead.

**Brands.** Choose **All brands** to show only the brands you want, or to hide some. You can choose as many as you like. Photos from Wallhaven do not say which brand they show, so a hidden brand can still turn up there.

**Filters.** Very white backgrounds are hidden from the start. Turn on **Only 16:9** if you want only photos in the shape of most screens. Under **Your filters** you can also hide titles with certain words, such as `SUV, concept`, or show only those. What a filter hides is under **Probably not**, so you can check that nothing good is lost. Only photos that were never loaded, because their title or shape already ruled them out, are not there.

**Duplicates.** The same photo often turns up on several websites. Concours recognises it, even in another size or crop, and rejects the copy for you. You find it under **Rejected** with the reason, and can still approve it there. If the app is not quite sure, the copy goes to **Probably not** instead. Copies do not count in your statistics.

**Wallpapers you already have.** Concours knows the pictures in your folder for approved wallpapers, and rejects those photos in the same way. If you have more in another folder, enter it in **Settings**. The app never changes those files.

**Statistics.** This tab shows how many of the wallpapers you approve, for each website and each brand. A brand appears once you have decided about 10 of its photos.

## Let AI hide renders and art (optional)

Many car wallpapers are computer renders, not photos. Concours can add an AI model that recognises most of the obvious ones, as well as art, game pictures and photos without a car. It runs on your own computer, so no pictures are sent anywhere.

Open **AI model** at the top right and choose **Download and set up**. The download is 6.2 GB, and you need a graphics card with about 7 GB of free memory, which usually means an 8 GB card or better. The app tells you if yours seems incompatible. You can remove the model on the same page.

With the model you can also filter by what a picture shows, such as `people` or `the inside of a car`.

It makes mistakes now and then, so look through **Probably not** from time to time. [How well it did in our tests](DETAILS.md#how-well-the-filters-work)

## All the keys

You can do everything with the mouse too.

**One photo at a time**

| Key | What it does |
| --- | --- |
| `↑` or `A` | Approve |
| `↓` or `X` | Reject |
| `→` | Skip this car |
| `←` | Go back to the photo before. Your choice about it stays unless you make another one, and `→` goes forward again |
| `Space` | See the real picture as large as your screen allows, until you decide about it |
| `+` and `-`, or `Ctrl` + mouse wheel | Make the photo larger or smaller. It stays like that for the next ones |
| `Ctrl` + `0` | Back to the usual size |
| `Shift` + arrow | While you see the real picture: choose the part that fits your screen |
| `↑`, `↓`, `→` in **Framing** | Looks good, remove, later |
| `U` | Undo |
| `Esc` | Close |

**A page of photos**

| Key | What it does |
| --- | --- |
| Arrow keys | Move around |
| `A` | Approve |
| `X` | Reject |
| `S` | Skip this car |
| `U` | Undo |
| `Space` | See the photos one at a time |
| `N` | Reject all photos left on this page, and go to the next page. Under **Probably not**, only those you have scrolled past |
| `Shift` + `S` | Skip all cars left on this page, and go to the next page |

`F11` turns full screen on or off.

The size in the corner of a photo is that of the picture you would get. Yellow means that it is smaller than your screen and may look a little soft.

## Update, move or remove it

When a new version is out, a short line at the top of the app says so. Press **Update** there, and Concours downloads it, closes, and opens again as the new version. Your choices, your wallpapers and the AI model stay as they are. Nothing is installed before you press the button, and you can turn the message off in **Settings**.

For everything else, close the app first.

| | Zip file | Installer |
| --- | --- | --- |
| **Update by hand** | Drag the `Concours` folder from the new zip file over yours and replace the files. Do not delete your old folder first, because your choices are in it. | Open the new setup file. |
| **Move** | Move the whole folder, also to another computer. | |
| **Remove** | Delete the folder. | Use Settings > Apps in Windows. |

Your approved wallpapers stay when you remove the app, unless you chose to keep them inside its folder. In that case, Windows does not let you move or delete the folder while the slideshow shows it. Choose another background first, and start the slideshow again after moving.

## Back up your choices

In **Settings**, choose **Save a backup…** to put your choices, settings and previews in one file. **Restore a backup…** brings them back, also on another computer. It replaces the choices that are there, and takes effect when you close Concours and open it again.

The wallpapers themselves are not in the backup. Concours downloads any that are missing again. Your key for Alpha Coders is not in it either, so enter that again on a new computer.

## Questions

**Where are my choices kept?** In the folder `data` beside the app. If you used the installer, in `%LOCALAPPDATA%\Concours\data`; you can paste that into the address bar of File Explorer. Delete the folder to start over.

**Can I always get the largest picture?** Yes, tick **Always download the highest resolution available** in **Settings**. Otherwise the app picks the version that fits your screen best.

**Why does it stop loading?** It keeps up to 60 wallpapers ready and then waits until you have decided about some, so it does not burden the websites.

**What if a website changes?** Then the app may not be able to read it any more. It says so, leaves it alone for some hours, and goes on with the other websites. An update of Concours can usually fix it, so please report it if it lasts.

**Does it work on a Mac or on Linux?** It should, but it has not been tested there and takes a few more steps. See [Run it without the packages](DETAILS.md#run-it-without-the-packages).

## When something goes wrong

In **Settings**, under **About**, choose **Report a problem…**. That opens a form on GitHub, where you need a free account. Say what you did and what happened. **Show the error log…** gives you technical details that you can copy into it. Read them first, because everyone can see your report. The app sends nothing by itself.

If you found a security problem, please [report it in private](SECURITY.md).

## Be fair to the websites and photographers

Concours loads small previews, one at a time from each website, and only a little ahead of you. It downloads a full picture only when you approve it or ask to see it, and it follows the rules that each website sets for apps. It never uses the pictures or your choices to train AI.

The pictures belong to their makers. Keep them for your own desktop, and do not publish them.

## Licence

Concours is free software under the [GNU General Public License, version 3](LICENSE). You may use, change and share it. If you share it, changed or not, pass on the same rights and offer the source code. It comes without any warranty.

There is one [additional permission](licences/Concours%20additional%20permission.txt), so that the Microsoft files the app needs may be passed on with it. The other software in the packages has its own licences, which are in the folder `licences` of the app. None of this covers the wallpapers.
