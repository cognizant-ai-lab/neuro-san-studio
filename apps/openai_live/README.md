# GPT-Live voice demo

## Clone and install

Use Git, Python 3.12, and a browser with a microphone. These commands use a
macOS or Linux shell.

```bash
git clone --branch feature/openai-live-demo https://github.com/cognizant-ai-lab/neuro-san-studio.git
cd neuro-san-studio
python3.12 -m venv venv
source venv/bin/activate
python -m pip install -r requirements.txt
```

## Run the voice demo

From the repository root, export an OpenAI project API key with access to
`gpt-live-1.1` and `gpt-6-luna`. The voice demo reads the key from the shell
environment. Paste it at the hidden prompt and press Enter.

```bash
printf 'OpenAI API key: '
read -r -s OPENAI_API_KEY
printf '\n'
export OPENAI_API_KEY
python -m apps.openai_live.live_demo_app
```

Open <http://127.0.0.1:8765/> and select **Start conversation**. Allow microphone
access if prompted and wait for “Connected.” If the browser pauses playback,
use the play button on the audio control.

The server keeps the API key in its environment. The browser sends and receives
audio over WebRTC. GPT-Live delegates lookups to a Responses backend, which
chooses a function. The Python server runs it and returns the result over a
sideband WebSocket.
See the [GPT-Live WebRTC guide](https://developers.openai.com/api/docs/guides/voice-webrtc?api=live)
and [delegation guide](https://developers.openai.com/api/docs/guides/live-delegation).

## Voice prompts to try

- Say “Hello.” A spoken reply should leave **Tool activity** at “None yet.”
- Ask “What time is it in Tokyo?” Expect **Current time** and a time in
  `Asia/Tokyo`.
- Ask “What's the status of demo order DEMO-123?” Expect **Demo order status**
  and “shipped.” Asking about `DEMO-456` should return “processing.”
- Ask “What's the status of demo order DEMO-999?” Expect **Demo order status**
  and a reply that the order wasn't found.
- Ask the assistant to count slowly to ten. Interrupt it by asking for a short
  joke instead. Check that it responds to the new request.

Select **End conversation** and wait for “Conversation ended.” The microphone
and peer connection close when GPT-Live acknowledges the request. Press
**Ctrl+C** in the terminal to stop the local server.

## Ask a Neuro-SAN network

The greeting, clock, and demo orders work with the voice server alone. To try
`ask_neuro_san`, open a second terminal in the same repository, activate the
same environment, and export `OPENAI_API_KEY` there too. With the default
Neuro-SAN configuration, the project also needs access to `gpt-5.2`.

```bash
source venv/bin/activate
python -m neuro_san_studio run --server-only --server-http-port 8080
```

When the Neuro-SAN server is ready, use the same browser page. The demo calls
`127.0.0.1:8080`, sends one query, and returns the final answer for GPT-Live to
speak. Stop each server with **Ctrl+C** in its terminal when you finish.

Edit or add a `[[networks]]` entry in [network_catalog.toml](network_catalog.toml)
to change which served networks the demo can call. Each entry gives the runtime
name, display label, kinds of requests it handles, and one example prompt.
Save the file, end the current conversation, and select **Start conversation**.
The new conversation uses the saved catalog for both routing prompts and the
tool's allowed network names. You can keep the demo server running.

The Neuro-SAN server needs to be serving any network you add. Use `networks = []`
as the entire catalog to run the demo with just the time and order tools. If a
catalog edit prevents a conversation from starting, check the demo server log
for the error, fix the file, and try again.

1. Ask “Ask Neuro-SAN for a two-word greeting for a newly discovered planet.”
   Expect **Ask Neuro-SAN (basic/hello_world)** and a short spoken greeting.
2. Ask “Who recorded Yellow Submarine?” Expect **Ask Neuro-SAN (basic/music_nerd)**
   and “The Beatles.” To emphasize the handoff, say “Ask Neuro-SAN's Music Nerd
   who recorded Yellow Submarine.”
3. Ask “Where can I get coffee at 2 a.m.?” Expect **basic/coffee_finder returned an answer**
   and “Joe’s Gas Station.”

**Tool activity** first shows the network GPT-Live requested. When the demo
receives the result from Neuro-SAN, the entry shows which network returned an
answer or reports that the request failed.

## Run the demo tests

From the repository root, install the test dependencies in the virtual
environment. The tests use mock OpenAI and Neuro-SAN responses and run without
an API key.

```bash
source venv/bin/activate
python -m pip install -r requirements-build.txt
python -m pytest tests/apps/openai_live --no-cov
```
