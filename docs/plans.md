# Connect Claude, ChatGPT or your own server

Viola needs one free key first, from Gemini or Groq. For better results in complex tasks, connect the plan you already pay for. Both ways cover this PC and the phone paired with it.

## ChatGPT (Plus, Pro, Business)

1. Viola > Settings > **Connect ChatGPT** > **Continue with ChatGPT**.
2. Sign in on OpenAI's page in your browser and allow Viola to use your plan. Viola never sees your password.
3. Give Viola a task. It says "Using ChatGPT plan".

- Viola's use counts towards your plan's limits, together with your own chats. **Manage usage** in Settings opens OpenAI's page about it.
- The sign-in is kept encrypted for your Windows user on this PC. Remove it in Settings to sign out.
- The microphone needs a free Groq or Gemini key as well: a ChatGPT plan doesn't cover speech.
- This uses OpenAI's [ChatGPT plan usage for open-source apps](https://developers.openai.com/siwc/token-sharing-open-source). A paid or hosted version of Viola would need OpenAI's agreement first.

## Claude (Pro, Max)

Anthropic [doesn't allow](https://code.claude.com/docs/en/legal-and-compliance) other apps to sign in with a Claude plan or send requests through it, so
there is no Claude sign-in inside Viola. It works the other way round: you talk to Claude in Claude's own app, and Claude uses Glide as its hands.

1. Install the Claude app from [claude.ai/download](https://claude.ai/download) and sign in there.
2. Viola > Settings > **Connect Claude** > **Add Viola to Claude**. Viola puts the file `Viola for Claude.mcpb` in your Downloads folder and shows it.
3. In the Claude app: Settings > Desktop app > **Manage** next to Extensions > Advanced settings > **Install Extension**, and choose that file. (An older
   Claude app has Extensions directly in its Settings.)
4. Keep Viola open and give Claude a task: "Use Glide to open my downloads and sort them by size", or "... on my phone".

- Claude gets what the screen shows during a task (its text and a picture), as any model does that Viola works with.
- Viola's own rules stay on: it asks you itself before it sends, deletes or buys, and stays out of password and banking windows.
- Each step goes through a chat with Claude, so this is slower than ChatGPT or an API key inside Viola.

## Your own AI server

Any address that speaks OpenAI's chat format works: LM Studio, llama.cpp or vLLM on this PC, or a service such as DeepSeek.

1. Viola > Settings, where a key goes: paste the address, for LM Studio `http://localhost:1234/v1`.
2. If the server wants a key, add a space and the key. To choose the model yourself, add another space and its name.

- Viola tries it with one small question and says which model answers, and whether it can see pictures.
- A model without pictures gets the screen's text only. That is enough for most apps, but not for drawn ones like video editors.
- On the internet only `https` addresses are used. Plain `http` is for this PC alone.
- Viola still needs one free key from Gemini or Groq, for speech and everyday tasks.
- A server on the internet whose model sees pictures takes the bigger tasks. Any other one helps out after your keys.
