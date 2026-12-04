# Changelog

## Browser extension 0.2.0

Not part of the app: unpack the new [zip](https://github.com/cyberjunky/home-assistant-apps/raw/main/app-mybrain/mybrain-browser-extension.zip) over the old folder and press the reload arrow on its card in `edge://extensions`. Edge asks for one more permission (changing the headers of the extension's own requests to Home Assistant).

- **📎 Files from the PC:** the popup has a **📎 Files** button: photos, PDFs, code, up to 100 MB each, also by dropping them on the popup or pasting a screenshot into the note. They go to MyBrain through Home Assistant's ingress, as **+ Add** does, so they land in the token's user's MyBrain. Needs MyBrain 0.1.10.
- **Only a note:** untick the page in the popup and the note is saved by itself.
- **Save and test** in the options checks links and files separately.

## 0.1.10

**After updating:** reload the MyBrain page once.

- **📎 Files:** **+ Add** has a **📎 Files** button: photos, PDFs, code, any file up to 100 MB each, also by dragging them onto the dialog or pasting a screenshot. On the phone, open MyBrain in the Home Assistant app and the button opens the phone's own picker; sharing a file *to* the Home Assistant app isn't possible, the companion app only accepts text. Each file is an item of its own with your text as its note: pictures get a thumbnail and open full size, videos and sounds play, text and code files are searchable. **Open** and **Download** in the item; deleting the item deletes the file.
- **Notes keep their spacing:** a typed or shared note without links keeps its line breaks and indentation, so pasted code stays readable.

## 0.1.9

**After updating:** reload the MyBrain page once.

- **The search row lines up:** on the Inbox and the Library the order menu, the view buttons and Surprise me are as tall as the search box.

## 0.1.8

**After updating:** reload the MyBrain page once.

- **Mind map: clicking a part works everywhere.** In the see-through brain a click on a part's area could pick the part behind it; now a part inside wins when you click on it, and otherwise the part you see. The brain is always see-through, so the X-ray button is gone.
- **The view icons say what they do:** ⊞ (four big squares) is cards, ▦ (a finer grid) is compact.

## 0.1.7

**After updating:** reload the MyBrain page once, so the browser picks up the new pages.

- **🧠 Mind map:** a new page with your library on a 3D brain you turn all the way round. Every category sits on the part of the brain that does that kind of work (Tech on the prefrontal cortex, Home Assistant on the brainstem that runs everything on its own, recipes on the insula that tastes), each with its name and what it does; each saved item is a bead on its part. It opens in X-ray, so the parts inside show. Click a part and its items open on the right half, to search, filter by topic and open.
- **Compact view:** besides cards and a list, the Inbox and the Library show compact cards, five across: the picture, the title and the category, with the buttons as icons.
- **The Library has a header** like the other pages, with how many items there are; on the Inbox, Surprise me sits at the end of the search row, as on the Library.

## 0.1.6

**After updating:** nothing to do.

- **🎲 Surprise me** on the Inbox and the Library (or the key `r`): opens one item at random from those the page shows, so with a search or filter set it picks from those. `r` again in the item for another.
- **The Inbox has the Library's tools:** a search box (`/`), the same order menu (newest, oldest, ★ first, by date, last changed) and cards or a list.
- **Typing in a search box is never undone:** a redraw while you typed (every few seconds during an import) could put the old words back.

## 0.1.5

**After updating:** nothing to do. Items the rules sorted while the AI failed can be sorted by it with **✦ Sort again**.

- **When the AI fails, the items wait for it:** a rate limit, no credit or the service down no longer hands them to the rules. The AI is tried again after 30 seconds, then 1, 2, 4 … minutes, at most every 15 minutes, with one item first; its first answer sorts everything that waited. The status bar shows how many wait and when the next try is.
- **Show more stays:** while a big batch was being read (an import), the list went back to its first page every few seconds, undoing Show more. It now keeps what you opened, and redraws at most every 10 seconds while the batch runs.

## 0.1.4

**After updating:** to merge shop items saved twice before this version, open one and press **⟳ Read again**.

- **The same product is one item:** AliExpress and Amazon links are compared by product number, and bol.com, Coolblue, eBay and Marktplaats links without what comes after "?", so a product found through two searches is no longer saved twice. AliExpress' and Amazon's short share links (a.aliexpress.com, amzn.eu) are followed.
- **Export to CSV** on Info: one row per item with its link, note, category, tags and dates, for a spreadsheet.
- **Danger zone** on Info: delete all your own items, with their pictures and history, after typing DELETE. What others saved stays.
- **An item's history is readable:** each line has the time, and says "Shared from <your phone>", "From the browser" or "Added with + Add" instead of "share", and "by the AI" instead of "by ai".

## 0.1.3

**After updating:** open an item that has no picture (AliExpress, for example) and press **⟳ Read again**.

- **Pictures from AliExpress:** its image server sends AVIF when asked for it, a format the app can't open, so those cards showed a letter instead of the product. Pictures are now asked for as WebP, JPEG or PNG.

## 0.1.2

**After updating:** nothing to do. Set **AI Task entity** if you haven't yet; it now shows in the form.

- **Bring in what you already have:** `tools/import_to_mybrain.py` puts Google Keep notes and Gmail (from Google Takeout), browser bookmarks or a text file of links into MyBrain, once, as shares. See DOCS.md.
- **The Add dialog's text field** is a proper box again, not one squashed line.
- **AI Task entity is always in the form:** it was hidden under "Show unused optional configuration options" until filled in, while it is the one option to fill in for AI sorting.

## 0.1.1

**After updating:** put your AI Task entity in the option **AI Task entity** (for example `ai_task.ai_deepseek_ai_task`). Without it, the built-in rules sort.

- **The AI is the one you choose:** MyBrain no longer looks for an AI Task entity by itself. The option *AI Task entity* says which one sorts; empty means the built-in rules. The option *Sort with AI* is gone, since it would say the same.
- **Asks Home Assistant only for what it needs:** the household's names come from the person entities, once at the start and when someone new shares; a phone's name is asked for when it shares. Before, the app read all of Home Assistant's states every ten minutes and the whole device list at every connect.

## 0.1.0

**After updating:** nothing to do. Open **MyBrain** from the sidebar, then on your phone share any link to the **Home Assistant** app.

- First version. What is shared to the Home Assistant companion app is saved at once; the page behind a link is read (title, picture, text) and the item sorted into a category with tags, what it is for and a priority, by an AI Task entity in Home Assistant when there is one, otherwise by built-in rules. An inbox to work through, a searchable library with filters, an overview with what is saved and handled, what is waiting and what is being forgotten, the history of everything, adding by hand, an export of everything as JSON. Items can have a due date and an on date (the AI fills them in when the content names one); open items with a date are kept in a Local Calendar (`calendar.mybrain`), and `sensor.mybrain_next` holds the next one. `sensor.mybrain_inbox` holds the size of the inbox. Every Home Assistant user has their own MyBrain: a share belongs to the user the phone is signed in as, items are private until their owner shares them with the household (or shared by default with `share_by_default`), shared items can be browsed by the others and saved to their own, and the sensors and a personal calendar exist per user, next to a household calendar.
