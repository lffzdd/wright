# Models and providers

[User guide](README.md) · [简体中文](zh-CN/models.md)

## Connect a provider

In **Settings → Models → Providers**, enable the provider and supply its key. Then choose the main model in the **Models** tab. For Qwen, enter the endpoint for your own workspace. If a model is missing, add its exact ID under the provider. Start a new session and send a short question to check the connection. The provider may charge for this request.

### Choose what each model is for

**Settings → Models → Models** has every use of a model in one place: the main model, the ones for quick tasks, planning, fallback, memory and review, and those for images, speech, the knowledge base and memory search. Image, speech, embedding and rerank models are not used until you choose one.

Thinking and **Context length** are right below the main model. The slider goes up to what that model can take.

Open a provider under **Providers** to see its models by kind. The **…** menu of a model assigns it from there. A name you add yourself is listed under the kind its name suggests, or as a chat model.

### Where keys are kept

Wright saves a key in the system keychain: Keychain on macOS, Credential Manager on Windows, or the Secret Service of your Linux desktop. Without one, for example on a server, it uses `~/.wright/.env`, which only your account can read. The provider's row says which of the two holds its key.

To take along keys saved before, choose **Move to the keychain** in **Settings → Models → Providers → Keys**. A key leaves the file only after it was read back from the keychain. If a move fails, the key stays where it was and keeps working. To use the file only, set **Where keys are kept** to **File** or `WRIGHT_KEY_STORAGE=file`.

Environment variables keep working and win over both.

For terminal use, you can also put the provider's key in `~/.wright/.env` under its own variable, such as `DEEPSEEK_API_KEY`. Pick a model with `--model PROVIDER/MODEL`, or with `/model` in a session, and make it the default with `/settings set llm.model PROVIDER/MODEL`. Keep keys out of chat, Git and `settings.json`.

## Use a ChatGPT plan

Run `wright --chatgpt-login`, complete sign-in in the browser (or copy the link it prints into another browser on the same computer) and check `wright --chatgpt-status`. Choose an OpenAI model. An OpenAI API key takes precedence over plan access. Use `wright --chatgpt-logout` to disconnect.

The sign-in also searches the web when no Tavily or Brave key is set. A search uses your plan too. Change the service or turn it off under **Tools → Built-in → Web and search**.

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
