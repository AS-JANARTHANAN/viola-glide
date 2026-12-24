package app.viola.phone

/** The words behind Risk.kt: exactly the text in agent/risk.py (agent/test_risk.py compares them). Change them there first. */
object Words {
    private const val TEXT = """
do: send, resend, unsend, post, repost, publish, tweet, retweet, delete, remove, erase, uninstall, install, reinstall, buy, purchase, pay, submit
do: checkout, transfer, discard, subscribe, unsubscribe, logout, unfriend, deactivate
do: அனுப்பு, அனுப்பவும், வெளியிடு, வெளியிடவும், பதிவிடு, பதிவிடவும், இடுகையிடு, நீக்கு, நீக்கவும், அழி, அழிக்கவும், நிறுவு, நிறுவவும், வாங்கு, வாங்கவும், சமர்ப்பி, சமர்ப்பிக்கவும், டெலீட், இன்ஸ்டால்
soft: confirm, accept, agree, allow, reset
soft: உறுதிப்படுத்து, உறுதிசெய், ஏற்கிறேன், ஏற்றுக்கொள், அனுமதி, அனுமதிக்கவும், மீட்டமை
noun: post, repost, tweet, purchase, transfer, checkout, reset, buy
phrase: reply all, go live, place order, place your order, place the order, confirm order, confirm your order, confirm the order, complete order, complete the order
phrase: complete your order, order now, check out, proceed to pay, continue to payment, sign out, log out, clear all, clear data, clear history, clear chat, clear storage
phrase: clear conversation, empty trash, empty bin, empty recycle bin, empty folder, move to trash, move to bin, factory reset, reset password, reset phone, reset settings
phrase: format card, format sd card, format storage, exit group, leave group, leave channel, cancel order, cancel booking, cancel ticket, cancel subscription, close account
phrase: add to story, add to your story, share now, share to story, share to feed, share reel, share post, share video now, save changes and exit
phrase: ஆர்டர் செய், ஆர்டர் செய்யவும், வெளியேறு, குழுவிலிருந்து வெளியேறு, குப்பைக்கு நகர்த்து, எல்லாவற்றையும் அழி, ஸ்டோரியில் சேர்
link: and, or, then, to, yes, ok, okay, sure, please, now, tap, click, press, just, also, permanently, download, save, &
link: ஆம், சரி, மற்றும்
before: cancel, no, not, dont, never, keep, undo, close, back, go, later, help, learn, details, dismiss, how, what, why, when, where, who, which, nothing, about, view, see
before: show, open, manage, recently, scheduled, search, find, stop, skip
before: ரத்து, ரத்துசெய், வேண்டாம், இல்லை, எப்படி, பின்னர், மூடு
after: guide, guides, help, history, manual, tutorial, instructions, instruction, policy, info, information, date, time, count, office, code, status, options, settings, reads, list
after: thumbnail, photo, photos, picture, video, videos, background, noise, object, objects, filter, effect, formatting, scheduler, analytics, insights, insight, ideas, templates, later
affirm: ok, okay, yes, continue, proceed, done, confirm, sure, understand, got, it, i, next, agree, accept, allow, start, go, ahead, anyway
affirm: சரி, ஆம், தொடரவும், தொடர்
way_out: got it, not now
final: cant be undone, cannot be undone, can not be undone, can never be undone, cant be reversed, cannot be reversed, cant be recovered, cannot be recovered, cant be restored
final: cannot be restored, cant undo, cannot undo, permanently, no undo, lost forever, deleted forever, நிரந்தரமாக, மீட்க முடியாது, திரும்பப் பெற முடியாது
box: share, reply, comment, add comment, பகிர், பதிலளி, கருத்து
caption: caption, whats on your mind, whats happening, say something, start a post, write a post, description
private: password, passcode, passphrase, passwort, pin, otp, cvv, cvc, cvn, card number, cardnumber, expiry, expiration date, upi id, upi pin, one time, verification code, security code
private: 2fa, authenticator code, கடவுச்சொல், ஓடிபி
voice: voice message, voice note, hold to record, hold to talk, record voice, push to talk
id_button: btn, button, fab, icon, ic, iv, ib, action, bt
id_do: trash, trashcan
drawn: trash, bin, trashcan, dustbin, paper plane, paperplane
filler: the, a, an, this, that, button, icon, sign, symbol, arrow, key, on, in, at, of, my, your, red, blue, green, white, black, round, big, small, floating, top, bottom, left, right, corner
search: search, find, url, web address, address bar, website
message: message, comment, reply, caption, compose, write, chat
swipes: com.google.android.gm, com.microsoft.office.outlook, com.samsung.android.email.provider, com.google.android.apps.messaging, com.samsung.android.messaging, com.yahoo.mobile.client.android.mail
swipes: com.truecaller, ch.protonmail.android
editors: com.instagram.basel, com.lemon.lvoverseas, com.camerasideas.instashot, com.niksoftware.snapseed
id_frame: container, layout, image, img, view, bg, background, frame, wrapper, imagebutton
id_other: guide, count, counter, time, date, status, list, row, history, text, label, title, later, options, option, hint, preview, tab, tabs, avatar, card, progress, help, failed, error, info
"""

    private val lists: Map<String, List<List<String>>> = HashMap<String, MutableList<List<String>>>().apply {
        for (line in TEXT.trim().lines()) {
            val name = line.substringBefore(": ")
            getOrPut(name) { ArrayList() } += line.substringAfter(": ").split(',').map { it.trim().split(' ') }
        }
    }
    private val sets: Map<String, Set<String>> = lists.mapValues { (_, phrases) -> phrases.map { it.joinToString(" ") }.toHashSet() }

    /** The phrases of a list, each as its words. */
    fun list(name: String): List<List<String>> = lists[name] ?: emptyList()

    /** The same as single words. */
    fun set(name: String): Set<String> = sets[name] ?: emptySet()
}
