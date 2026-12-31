<!-- class: OPERATIONS · how to use the app. The Help page shows this file. -->
# Operator guide

## Install, update, remove

You need a Mac with an Apple chip (M1 or newer, macOS 12 or newer) or a 64-bit Linux, 2 GB of free space and the internet.

1. Open the program **Terminal**. On a Mac: press ⌘ and the space bar, type `Terminal`, press Enter.
2. Paste this line and press Enter:

```
curl -fsSL https://raw.githubusercontent.com/MKultra300/attention-gods-eye/main/install.sh | bash
```

   A Mac may answer **Possible malware, Paste blocked**. Apple shows this to people who seldom use Terminal, whatever they paste. Press **Paste Anyway**. If it says **Malware Detected** or **Malicious Script Blocked** instead, stop: then something is wrong with the line or with its address.

3. After a few minutes the app opens by itself: on a Mac in Google Chrome, and without Chrome in your usual browser. From now on one click on its icon opens it: on a Mac in the Dock, on Linux in the menu of programs. It starts by itself when you sign in to the computer. When you take the icon out of the Dock, it stays out; you still find it under **Applications** in your home folder.

* **Speech parts** (about 700 MB) are fetched only when a video of your own needs them. Sharing never does.
* **Switch it off:** [Health](#/health), then **Switch the app off**. Its icon starts it again. While it is off, nothing is read or posted.
* **Newer version:** the app looks every hour whether there is one. Home then says **Version … is ready**. Press **Update now**, type your password, done: the app is away for some seconds and comes back by itself. If the new version does not work, the old one comes back, and the app says why. [Changes](#/changes) shows the version in use and what is new, with **Look now**.
* **Something is broken:** paste the line above once more. It repairs the program and brings the newest version. Your work stays.
* **Remove:** the same line with ` -s -- --remove` behind it. Your work stays in the folder `.attention`, and a later installation goes on with it.
* **A Linux computer where nobody stays signed in** ends the app when you sign out. `loginctl enable-linger`, typed once, keeps it running.

## The first minute

1. Type your name, choose a password, press **Start**. Write the password down. Next time the app asks for the password alone.
2. The app reads what people watch right now. After that it does so every hour, also when no window is open.
3. Paste the address of your channel, for example `youtube.com/@yourname`. It stands under everything you share.
4. Press **Share**. Every network you ticked opens with the finished text. Press the last button there. The next clip is waiting already.

## Share a clip

[Home](#/home) shows the clip that is watched most and that you have not shared or skipped yet.

* **Share** opens the networks with a tick below the clip. X, Threads, WhatsApp, Telegram and Bluesky have the text in place already, and Reddit the title and the link. On Facebook, YouTube and LinkedIn you paste the text: it is already copied.
* **Skip** shows the next one. **Undo** brings a clip back, after Share as well.
* **Hour, Day, Week, Month** and the language choose another list. A press on a country of the globe shows the clip that is first there.
* **The picture** plays the clip in the player of its own network. Before you press, that network hears nothing of you.
* **From TikTok, Instagram, Facebook or anywhere:** copy the link of a clip and paste it anywhere in the app. It is ready to share at once.
* TikTok, Instagram and YouTube Shorts take no links from other networks. For a clip that lives on TikTok or Instagram the app offers **Repost** there.
* The pages open where the app opens: on a Mac in Google Chrome, and without Chrome in your usual browser. Sign in to your networks there once. If only one page opens for each press, the button says which one is next. To open all at once, allow pop-ups for the app: the sign stands at the end of the address bar.
* The app cannot look into your accounts. It writes down which pages it opened. [Post](#/post) holds that book; **It did not go out** takes a line back.

**Everything goes out as the clip's own link with its maker's name.** Nothing is copied, so there is nothing to strike.

## Let the app post by itself

Connected once, a network takes the link from the app itself: no page opens, and you press nothing there.

* **X, your Facebook page, LinkedIn, Threads:** through [Buffer](https://buffer.com), with one key for all. Its free plan carries three of them and about 16 posts a day for each. By itself a clip goes there every 3 hours on that plan, and every hour on the paid one.
* **Telegram, Discord, Bluesky, Mastodon:** directly, for nothing.
* **X through its own door:** X takes money for each post. It works when the app is set to Paid or Both, see [Costs](#/money).
* **Others:** through Zapier, Make, IFTTT or n8n, if you have an account there. Put the field “text” into the post there, and for X the field “short”, which fits into 280 letters.

1. Press **Connect a network** on Home and choose one. The form says what to do there; it takes about two minutes.
2. Sign with your password: links of clips, at this one place, at most 50 a day, for 90 days.
3. From now on **Share** goes there too. You have eight seconds for **Undo**; after that you delete the post there.

**Day and night:** tick *Also post the best clip of every hour by itself*, or choose **Change** later on [Post](#/post): every hour, every 3 or 6 hours, once a day, once a week, and in which languages. Nobody looks at these clips before they go out. Clips about harm and politics are left out of the lists, but no filter is perfect. Your computer has to be switched on and connected.

* [Post](#/post) shows what became of each post, with its link. **It may be there** means that the network did not answer: look, then press *It is there* or *Send it again*. The app never tries that by itself, so nothing stands there twice. When a network does not take a clip or does not answer, Home and the inbox say so.
* **Disconnect** ends the permission and deletes the key here. A week before a permission ends, the inbox asks you to renew it.
* **Pause a channel** and **Stop all publishing** work here too.

## An AI for the first line

The first line decides whether people stop. The app takes the title of the clip, for nothing. If you like, a model of Claude or GPT writes the line instead.

1. Press **Let an AI write it** below the clip on [Home](#/home), or on [Costs](#/money), and pick a model. Each one shows what 100 clips cost, from two cents to a few dollars.
2. The first time the form asks for a key from Anthropic or OpenAI. It links to the page where you make one. A ChatGPT or Claude subscription does not pay for this: the key has a small credit of its own.
3. The line stands above **Share** before anything goes out. If you don't like it, press **Use the title instead**.

* Another model later is one press, and so is going back to the app itself.
* The model is told the title, the language and the subject of the clip, nothing else. The link, the maker's name and the way to your channel are always written by the app.
* Clips from YouTube's own list keep their title, because YouTube does not allow its data to be used for this.
* When a model does not answer, wants a new key or your limit is reached, the title goes out as before. The app tries again by itself and tells you in the inbox if it needs you.
* In **Free** the AI rests, because it costs money.

## It learns

After six choices the app brings clips like those you share to the front, by language, subject, length and maker. A clip moves by a few places at most, and the reason stands beside it. [Post](#/post) says what it learned, and there you switch it off or make it forget. The counts stay on this computer.

## YouTube's own list

YouTube shows what is viral to an app only with a free key of your own. It is the most useful minute you can spend here: press **Connect it** on Home and follow the steps. The key is kept encrypted on this computer.

## Home

* **The eye** shows the Earth as the Sun lights it at this moment, and what is watched most in each country. **Map** opens the globe into a flat map.
* **Four answers**: what is rising, what ships next, what needs a decision, how audience and costs are changing. If an answer says “unknown”, nothing was measured. It does not mean zero.
* **The last line** says whether everything runs and where the backup is.

Everything else stands in the menu under **More**.

## Post the video itself

Sharing the link is the fast way. A video on your own channel is worth more, and three kinds may stand there:

* **Free films** on the page [Viral](#/viral): their makers allow a copy. **Post the video itself** fetches one, finds its best moments and names the maker for you.
* **Clips of others whose maker says yes.** **More…** beside a clip holds a ready message to the maker, the way to remix it in its own app, and the button for the file once you have it.
* **Your own recordings.** Drop a file anywhere in the app, or open [Clips](#/clips).

You can change a clip's first words, its beginning and end, the part of the picture and the cover on its page. Throwing a clip away can be undone.

## Post a finished video

1. Open [Post](#/post). The next finished video waits there. Watch it.
2. Press **Post on TikTok**. TikTok opens in a new tab. The film is in your Downloads and the text is copied: drop the film in, paste the text, press the last button there.
3. Come back and press **Yes, next: Instagram**. So it goes through all networks you chose. The next clip follows by itself.

* **Skip** puts a clip away. **Undo** brings it back.
* Switch networks on or off with the boxes above the button. The app remembers it.
* You sign in at the networks yourself, in your own browser. The app never sees your passwords, and it cannot see whether a post is really up. It writes down what you say.
* A [connected channel](#/destinations) needs no last press: the app posts there by itself, within the limits you signed.
* Films you saved for posting lie in your Downloads. The app cannot delete them there.

## A video from facts

The app can write and speak short films about the sky. It does so only when you switch it on.

1. Open [Workflows](#/workflows) and set how many stories a day you want. The sources are already on: news lists, official space bulletins, a sky calendar.
2. A story appears on the [Board](#/board) when its facts are checked. You do not have to pick one.
3. Open an edition marked **Needs your review**. Watch it to the end once.
4. Choose **Record a review**. Someone who reads the language gives five short marks. A machine cannot do this step.
5. Choose **Approve for a destination**. The list shows every destination and what it still needs.
6. Without a connected channel, choose the **Download package**. It saves the video, the picture, the subtitles and the text for you to post yourself.

## Connect a channel

1. Open [Destinations](#/destinations) and choose **Add a destination**.
2. You need a client ID and a client secret from the platform's developer page. The form says where to find them. They are kept encrypted on this computer.
3. Choose **Connect it**. The platform asks you for permission in its own window. You come back here by yourself.
4. Choose **Allow posting** and set who may see posts, in which languages, how many a day and until when. Nothing is posted without this signed permission.

Start with **Only you** as the audience. A private post proves that the way works. It does not prove that people can see it.

## Correct a mistake

* **Before it is out:** open the edition, choose **Edit the text** or **Change the voice**. A new revision is made. Other languages stay as they are.
* **A fact was wrong:** open the story and correct the statement. Every edition that uses it is frozen at once, in all languages.
* **It is already out:** a recall opens by itself. For each post choose to replace it or to take it down. The recall stays open until the platform confirms. A post you made by hand stands under **Take these down** on the page Post until you say that it is gone.

## Pause or stop

* **Pause a channel** stops one channel. **Stop all publishing** stops everything. Both work from every page.
* A post that was already handed over is listed, because it may still appear. Posts that a platform would publish later by itself are cancelled, and the result is shown.
* If this device has no connection, the page says **not confirmed** and tries again every second.
* Only the owner can resume, with the password.

## Costs

[Costs](#/money) has one switch with three positions. Each shows what it costs a month with your networks and your number of clips a day.

* **Free:** nothing can cost money. What has a free door goes out by itself. For the rest a page opens with the finished text. The app starts like this, and one press brings you back here at any time.
* **Paid:** everything goes out by itself and no page opens. What the app has no door to is left out.
* **Both:** free where it is free, paid where that saves you a press.

Paid and Both ask for your password and for the most that the app itself may spend in a month. The app itself pays for two things only: posts through X's own door, and first lines by an AI. The price is put aside before anything leaves, and at the limit nothing more is bought. Buffer and other services bill you themselves; the limit does not hold them. On the first day of a month the count starts again.

**Paying is seldom needed:** with three networks or fewer beside Telegram, Discord, Bluesky and Mastodon, Buffer's free plan is enough, up to about 16 clips a day.

Record bills and income there too, under *Income, bills and your time*. Profit stays “unknown” until there is income. A bill that comes late can be given the day it belongs to. Amounts in another currency stand beside the sum and are not added in.

## The inbox

Every line says what happened, what it affects, by when it matters, what it costs, and the next step. One cause is one line, even if it stopped fifty jobs. If the inbox is empty, nothing needs you.

## Add or change something in the app

1. Open [Changes](#/changes) and write what you want in your own words.
2. You get a plan first: what it will do, examples, what it may touch, the highest cost, the risks.
3. When it is built, try it on a private copy of your workspace. Reject it, ask for a change, or approve it.
4. Approve it for some people first, then for everyone. **Undo** brings the old state back.

Rules, languages, routes and limits are changed under [Workflows](#/workflows). A preview shows which jobs, channels and costs are affected before anything is switched.

## What is proven

[Checks](#/checks) holds 27 questions about the app and shows what answers each of them. Open one to see the single sentences that were tried.

* **Go** means proven. **Hold** means that something is missing, and says what. Neither changes what the app may do: that is decided by you.
* **Run checks** tries everything that this computer can try. It takes about a quarter of an hour, in the background and behind your clips. Nothing is posted, spent or changed.
* Some answers only people can give, such as “four of five newcomers manage it alone”. Press **Write down a result** when somebody has tried it. The app adds them up.
* **Export proof** saves one file with every result, the receipts and the open risks. Names, addresses and titles are left out.

After an update most answers open again, because they were about the version before.

## Reviews in five languages

An edition in a language that nobody reviewed stays in Review. Add a person under [People](#/people), give them the role **Reviewer** and the languages they read. They can judge videos and stop publishing, and nothing else.
