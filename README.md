# Concours

At a concours, judges look at beautiful cars one by one and choose the best. With this app you do that with car wallpapers.

Concours shows you car photos from several websites. You approve the ones you like, and it saves them in one folder, in the best size for your screen. Point your desktop's slideshow at that folder, and your background changes to cars you picked yourself.

- **Quick to use:** one key to approve, one to reject, one to skip a car.
- **Less to look through:** photos with a very white background are set aside for you, and you can hide brands or add filters of your own.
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

1. Open Concours. The first photos appear within a few seconds.
2. Press `Space` to see them one at a time.
3. Press `↑` to approve a photo, `↓` to reject it, or `→` to skip that car.

Approved wallpapers are saved in **Pictures > Car Wallpapers**. You can choose another folder in **Settings**.

You first see one photo of each car. If you approve or reject it, the other photos of that car follow. If you skip the car, they do not.

Changed your mind? Press `U` to undo, or open the **Approved** or **Rejected** tab and choose again.

## Make it your slideshow

**Windows 11:** open Settings > Personalization > Background, choose **Slideshow**, browse to the folder and turn on **Shuffle the picture order**. **Windows 10** has the same page. New wallpapers join the slideshow as you approve them.

## See more of what you like

**Websites.** Tick the ones you want at the top of the page. Each tab remembers its own choice.

| Website | What to expect |
| --- | --- |
| [wsupercars](https://www.wsupercars.com) | Wallpapers of new and rare cars, mostly the manufacturers' own pictures |
| [Supercars.net](https://www.supercars.net) | Photo galleries of new cars, cars for sale and motorsport |
| [Wallhaven](https://wallhaven.cc) | Wallpapers added by its users: photos, but also art and game pictures |
| [Alpha Coders](https://alphacoders.com) | A similar mix. It needs a free [personal key](https://api.alphacoders.com/), which you enter in **Settings** |

**Brands.** Choose **All brands** to show only the brands you want, or to hide some. You can choose as many as you like. Photos from Wallhaven do not say which brand they show, so a hidden brand can still turn up there.

**Filters.** Very white backgrounds are hidden from the start. Under **Your filters** you can also hide titles with certain words, such as `SUV, concept`, or show only those. Everything that a filter hides is under **Probably not**, so you can check that nothing good is lost.

**Wallpapers you already have.** Concours knows the pictures in your folder for approved wallpapers. If you have more in another folder, enter it in **Settings**, and you are not asked about those photos either. The app never changes those files.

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
| `N` | Reject all photos left on this page, and go to the next page |
| `Shift` + `S` | Skip all cars left on this page, and go to the next page |

`F11` turns full screen on or off.

The size in the corner of a photo is that of the picture you would get. Yellow means that it is smaller than your screen and may look a little soft.

## Update, move or remove it

Close the app first.

| | Zip file | Installer |
| --- | --- | --- |
| **Update** | Drag the `Concours` folder from the new zip file over yours and replace the files. Do not delete your old folder first, because your choices are in it. | Open the new setup file. |
| **Update from "Car wallpaper picker"**, the app's name until version 0.11 | Unpack the new zip file so that `Concours` is beside your old folder, and open it. It takes over your choices. Then you can delete the old folder. | Open the new setup file. |
| **Move** | Move the whole folder, also to another computer. | |
| **Remove** | Delete the folder. | Use Settings > Apps in Windows. |

Your approved wallpapers stay when you remove the app, unless you chose to keep them inside its folder.

## Questions

**Where are my choices kept?** In the folder `data` beside the app. If you used the installer, in `%LOCALAPPDATA%\Concours\data`; you can paste that into the address bar of File Explorer. Delete the folder to start over.

**Can I always get the largest picture?** Yes, tick **Always download the highest resolution available** in **Settings**. Otherwise the app picks the version that fits your screen best.

**Why does it stop loading?** It keeps up to 60 wallpapers ready and then waits until you have decided about some, so it does not burden the websites.

**Does it work on a Mac or on Linux?** It should, but it has not been tested there and takes a few more steps. See [Run it without the packages](DETAILS.md#run-it-without-the-packages).

## Be fair to the websites and photographers

Concours loads small previews, slowly, and only a little ahead of you. It downloads a full picture only when you approve it or ask to see it, and it follows the rules that each website sets for apps. It never uses the pictures or your choices to train AI.

The pictures belong to their makers. Keep them for your own desktop, and do not publish them.
