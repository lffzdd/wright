# Models and providers

[User guide](README.md) · [简体中文](zh-CN/models.md)

## Connect a provider

In **Settings → Models**, enable the provider, supply its key and select a default model. For Qwen, enter the endpoint for your own workspace. If a model is missing, add its exact ID under the provider. Start a new session and send a short question to check the connection. The provider may charge for this request.

For terminal use, put the provider's key in `~/.wright/.env` under its own variable, such as `DEEPSEEK_API_KEY`. Pick a model with `--model PROVIDER/MODEL`, or with `/model` in a session, and make it the default with `/settings set llm.model PROVIDER/MODEL`. Keep keys out of chat, Git and `settings.json`.

## Use a ChatGPT plan

Run `wright --chatgpt-login`, complete sign-in in the browser and check `wright --chatgpt-status`. Choose an OpenAI model. An OpenAI API key takes precedence over plan access. Use `wright --chatgpt-logout` to disconnect.

## Set the reasoning effort

Many models can reason more or less before answering. The levels differ by model, and Wright shows only the ones the chosen model has, with its own default marked. Higher effort helps with hard problems, takes longer and uses more tokens. Set it for one conversation with `/effort high` in the terminal, or with the slider in the model menu under the message box in the Web console. `default` leaves the choice to the provider. The choice is saved with the conversation. **Settings → Models → Reasoning effort** sets it for new conversations.

## Connect a compatible server

Choose **Add provider** and enter your server details. The example below uses a local Ollama server.

![Custom endpoint form with the local Ollama URL and no API key](assets/guides/models.en.png)

After connecting, select a model or add its ID manually. To configure the same endpoint by file, merge this entry into `~/.wright/providers.json`.

```json
{"providers":{"ollama":{"name":"Ollama","base_url":"http://localhost:11434/v1","protocol":"chat","key_env":""}}}
```

Start the server separately. Run `wright --model ollama/MODEL_ID`, replacing `MODEL_ID` with an installed model that supports tool calls. Use `provider/model` when several providers offer the same name. For a remote gateway, verify the destination before supplying a dedicated key.
