# Make and change images

[User guide](README.md) · [简体中文](zh-CN/images.md)

Wright can draw an image for your project, or change one that is there, with an image model you choose.

## Choose an image model

1. In **Settings → Models → Providers**, connect a provider that has image models and enter its key. OpenAI and servers that speak its format, Google, Alibaba and SiliconFlow work.
2. In the **Models** tab, choose the **Image model**. If yours is not listed, choose **Enter a model name…**.
3. Some models offer an **Image quality**. Higher is slower and costs more.

A ChatGPT plan covers chat only. Images need an OpenAI key, or a key of another provider.

By file, set `images.model` to `PROVIDER/MODEL`, for example `/settings set images.model siliconflow/Kwai-Kolors/Kolors`.

## Ask for one

> Draw a wide banner for the README: a lighthouse at dawn, flat colours. Save it as `assets/banner.png`.

> Make it snow in `assets/banner.png` and leave everything else as it is.

The image appears in the conversation. It is saved in the project only when a file is named. You can also attach an image to your message and ask for a change.

Each provider offers its own shapes. Wright takes the nearest one, so the result can be a little wider or taller than you asked for.

## Cost and approval

The description, and any image you ask to change, go to the provider of the image model. Most providers charge for each image, and Wright records what they report. In the default mode Wright asks first. When edits in the project are allowed without asking, so are images.
