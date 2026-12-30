# Dictate instead of typing

[User guide](README.md) · [简体中文](zh-CN/voice.md)

Hold a key, talk, and let go. The words appear at the cursor, for you to change and send.

## Choose a speech model

1. In **Settings → Models → Providers**, connect a provider that has speech recognition and enter its key. SiliconFlow, OpenAI and servers that speak its format, Google and Alibaba work. A ChatGPT plan covers chat only.
2. In the **Models** tab, choose the **Speech model**. If yours is not listed, choose **Enter a model name…**.

`Qwen/Qwen3-ASR-1.7B` on SiliconFlow handles Chinese and English in one sentence well.

To keep recordings on your own computer, run a speech server that speaks OpenAI's format, add it as a custom provider with its address, such as `http://localhost:8000/v1`, and choose its model.

By file, set `voice.model` to `PROVIDER/MODEL`, for example `/settings set voice.model siliconflow/Qwen/Qwen3-ASR-1.7B`.

## In the web console

- Hold the microphone button, or `Ctrl+M`, and let go when you are done.
- Press it briefly to go on hands-free, and press it again to end.
- `Esc` discards the recording.

The browser asks for the microphone the first time. It gives it only to `localhost` and HTTPS addresses.

## In the terminal

- Press `Ctrl+Space`, talk, and press it again. Holding it works too. `/voice` does the same.
- `Enter` also ends the recording. It does not send the message.
- `Esc` discards the recording. `/voice retry` sends one again that did not get through.

On macOS, `Ctrl+Space` may switch the input source instead; use `/voice` then, or change that shortcut in System Settings. The terminal needs access to the microphone under **Privacy & Security → Microphone**.

Linux needs PortAudio (`sudo apt install libportaudio2`) or `arecord`. Over SSH the microphone in front of you cannot be reached; use the web console.

## Names from your code

Models often write `useReducer` as "use reducer". Wright knows the names of your project, its branch and the files you changed, along with common words of programming, and writes them as the code does. Models that take hints get these names with the recording.

## Who gets the recording

The recording goes to the provider of the speech model, and nowhere else. Its name is shown while you talk. Wright does not store recordings. A recording can be five minutes long.

Providers charge for recognition on their own terms. It is not part of the usage Wright shows.
