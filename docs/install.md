# Install Viola

You need Windows 10 or 11 (64-bit), about 200 MB of free space, and one AI key. A free one is enough.

## On the PC

1. Download `ViolaSetup.exe` from the project's [Releases](../../../releases) page.
2. Optional, but worth it: compare the file with `SHA256SUMS.txt` from the same page.

   ```powershell
   Get-FileHash .\ViolaSetup.exe -Algorithm SHA256
   ```

3. Run it. If Windows says "Windows protected your PC", choose **More info → Run anyway**. This appears because the setup isn't signed.
4. Choose a folder or keep the suggested one. No administrator rights are needed.
5. Enter your name, then paste a key from [Google AI Studio](https://aistudio.google.com/apikey) or [Groq](https://console.groq.com/keys).
6. Press **Start Glide**. A small bar appears at the top of the screen. When it says **Listening**, say a task.

If Smart App Control is on, Windows blocks unsigned programs and offers no "Run anyway". Please don't switch it off just for Viola:
wait for a signed version, or [build it yourself](build.md).

## On the phone

You need Android 8 or newer, on the same private Wi-Fi as the PC.

1. Download `Viola-phone.apk` on the phone and open it. Android asks once whether your browser may install apps.
2. On the PC press **Connect a phone**. In the phone app, scan the code. If Windows Firewall asks, allow **private networks**.
3. Follow the page **Turn on Viola Glide**: open the Accessibility settings, find **Viola Glide** (on Samsung under *Installed apps*), and switch it on.
4. If Android says "Restricted setting": open Settings → Apps → Viola, press the menu at the top right, choose **Allow restricted settings**, and try again.

**Payment apps.** Many bank and payment apps refuse to work while an app from outside the Play Store has Accessibility access.
Viola switches its access off when you open one. Switch it on again afterwards.

## Better listening without limits

In **Settings → Your voice** you can download a speech model to the PC. It writes down English by itself, without using your key's limit.

## Update or remove

- **Update:** run the newer `ViolaSetup.exe`. Your keys, chats and settings stay.
- **Remove:** Windows Settings → Apps → Installed apps → Viola. You choose there whether your data goes too.
  If you added Viola to the Claude app, remove it there as well.

## When something doesn't work

| What you see | What to do |
|---|---|
| The bar says *Ready* and doesn't listen | Press the microphone in the bar. Check Windows Settings → Privacy & security → Microphone → *Let desktop apps access your microphone* |
| "The free limit is used up" | Wait for the time it names, or add a second free key. With a Gemini and a Groq key, Viola uses whichever is free |
| The phone isn't found | Put both on the same private Wi-Fi. Guest networks often keep devices apart. Then press **Pair again** |
| It presses the wrong thing | Press Esc twice, say "undo", and tell it the exact name on the button |
| Something else | Open an [issue](../../../issues). Never post your key |
