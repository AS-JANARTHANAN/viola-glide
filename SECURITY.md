# Security and privacy

## Report a problem privately

Please don't open a public issue for a security problem. Use the repository's **Security** tab → **Report a vulnerability**. Say which
version it is and how to repeat it, without real keys or personal data. Please wait for a fix before you write about it publicly.

Only the newest release gets fixes.

## What Viola doesn't do

- **Passwords, codes, cards:** it doesn't type them. Password fields are left out before anything leaves your PC.
- **Payments:** it doesn't pay or transfer money. On the phone it can place a cash-on-delivery order, only after you approve that very order.
- **Private windows:** bank pages, password managers and private browser windows are hidden from it.
- **Silent risky steps:** it asks before it presses a button that sends, deletes, posts, installs or orders, on the PC and on the phone. You press the
  answer: a spoken "yes" is not taken, and without an answer nothing is pressed. The phone app checks this itself, whatever the AI or the PC wants. A yes on
  the phone counts once, for that button on that screen. On the PC you can also allow a button for one chat or always.
- **Dangerous commands:** in a terminal you allowed, it still refuses command lines that wipe a drive, delete whole folders, switch off a protection of
  Windows or run a program straight from the internet. You can type those yourself.
- **Tricky links:** it opens only ordinary web links, and none that hide where they go.
- **One app only:** after "stay in Blender" it neither reads nor touches anything else.
- **Old screens:** a step planned for a screen that has changed since is dropped.

Glide goes by what an app calls its buttons: the name, the description, the name in the app's code and the words round them. On a screen that is only a drawing
it knows no more than what the AI says is there.

These checks lower the risk; they can't remove it. Text on a web page or in a mail may try to mislead an AI. Don't leave Glide alone with
accounts that matter, and use it only on devices and accounts that are yours.

## What leaves your devices

| What | Where it goes | When |
|---|---|---|
| Text of the window you work in, sometimes a picture of the screen | The AI provider you chose | While a task runs |
| Your voice | That provider, or nowhere when the speech model on your PC writes it down | Only while the bar says *Listening* |
| Tasks and screen text between phone and PC | Directly between the two, encrypted, over your Wi-Fi | While they are paired |
| Nothing but the question itself | GitHub's public release list | Only when you say "check for Viola updates" |
| Chats, history, routines, notes, settings, keys | Nowhere: they stay on your PC | |

There is no Viola server, and the makers of Viola receive nothing. What a provider keeps is up to its own terms; free tiers often allow it to use your data.

## Why the phone app asks for so much

- **Accessibility:** to read the names on the screen and to tap. It works only while a task or Glide is on, and shows a bar with a stop button.
- **Microphone:** only while the bar says *Listening*.
- **Camera:** only to scan the pairing code.

## Check your download

Every release has a `SHA256SUMS.txt`. The files aren't code-signed by a known publisher yet, so download them only from this repository's Releases page.
