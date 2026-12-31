# CampusConnect – University Network (Part B)

A multi-client TCP chat application with a browser interface, built for the **Computer Networks Lab**.

- **Group leader code:** 48
- **Scope of this repository:** Part B only (TCP chat server, Flask web interface, Flask-to-TCP bridge, tests, Wireshark analysis)
- **Part A** (network design and routing) is done separately and is not included here.
- **Prepared by:** ____________________

---

## 1. Project overview

CampusConnect is a simple text-based chat application. Users open a web page, register or log in with a username and a 4-digit PIN, and chat in a public group or in private one-to-one chats.

The browser cannot open a raw TCP connection, so a small **Flask-to-TCP bridge** opens a real TCP connection to the chat server on behalf of each browser user.

## 2. Technologies used

| Technology | Used for |
|---|---|
| Python 3.11+ | Backend programming |
| `socket` (TCP, IPv4) | Chat server and bridge connections |
| `threading` | One thread per client, locks for shared data |
| Flask | Web application on port 5000 |
| HTML, CSS, vanilla JavaScript | Browser interface |
| JSON (newline-delimited) | Message format over TCP |
| Wireshark | Packet capture and analysis |

No database and no frontend framework are used. Data is saved in two JSON files.

## 3. Features

- Multiple clients connected to one TCP server (tested design: 3 or more at the same time)
- Register and log in with a unique username and a 4-digit PIN (the PIN is saved as a hash)
- Username rules: 2 to 20 characters, letters, numbers and underscore, with at least 2 letters
- Public group chat (**Campus Group**)
- Private chat window for every person, including people who are offline (they see the message when they log in)
- Online and offline status with "last seen" times
- Joined and left notices
- Saved chat history, shown again after logging in
- Delete for me and delete for everyone (the text stays in the storage file, only marked as deleted)
- Date dividers (Today, Yesterday, 02 November), times with AM/PM, unread message badges
- Handling of unexpected disconnections, invalid messages and server errors
- Friendly messages when the chat server or website is not reachable
- Responsive layout for phones, tablets and laptops

## 4. Architecture

```
Browser Client
      |
      v
Flask Web Application (port 5000)
      |
      v
Flask-to-TCP Bridge
      |
      v
Python TCP Socket Server (port 5048)
      |
      v
Multiple Connected Clients
```

- The **browser** talks only to Flask over HTTP. It polls for new messages once per second.
- The **bridge** keeps one TCP connection to the chat server for each logged-in browser user.
- The **TCP server** accepts connections, starts a thread for each client, checks accounts, saves history, and delivers messages.
- TCP is a stream, so every message is one JSON object followed by a newline (`\n`). The receiving code collects incoming bytes in a buffer and only processes complete lines. One `recv()` call can therefore contain half a message or several messages.

## 5. Ports and network information

| Item | Value |
|---|---|
| TCP chat server | Port **5048**, TCP, binds to `0.0.0.0` |
| Flask web server | Port **5000**, HTTP, binds to `0.0.0.0` |
| Bridge target (default) | `127.0.0.1:5048` (Flask and the TCP server run on the same laptop) |
| Network block | `10.48.0.0/16` |
| Group AS number | `AS 65048` |
| ISP AS number | `AS 100` |

- **TCP 5048** carries the chat protocol. **Flask 5000** only serves the web page and the browser requests. They are two separate connections.
- **`10.48.0.0/16`, `AS 65048` and `AS 100`** are network design information from Part A. They are **not** application ports and are **not** used inside the code.
- Laptops on university Wi-Fi do not automatically get an address from `10.48.0.0/16`. The application always uses the **real IPv4 address** of the server laptop, found with `ipconfig`.

## 6. Folder structure

```
CampusConnect_PartB/
├── app.py                  Starts the Flask website (port 5000)
├── config.py               All settings (ports, limits, file locations)
├── requirements.txt        Python packages (Flask)
├── README.md               This file
├── server/
│   ├── __init__.py
│   ├── tcp_server.py       Opens the socket on 5048, accepts clients
│   ├── client_handler.py   Thread code for one connected client
│   ├── message_handler.py  Understands and answers each JSON message
│   └── user_manager.py     Accounts, online users, history, last seen
├── bridge/
│   ├── __init__.py
│   └── tcp_bridge.py       Flask-to-TCP bridge (one TCP connection per browser user)
├── routes/
│   ├── __init__.py
│   └── chat_routes.py      Web addresses used by the browser
├── templates/
│   └── index.html          The chat page
├── static/
│   ├── css/style.css       Styling
│   └── js/chat.js          Browser logic
├── tests/
│   └── test_chat.py        Automatic tests
├── data/                   Created automatically (accounts.json, history.json)
└── venv/                   Your virtual environment (not part of the project code)
```

## 7. Installation (Windows 10/11)

1. **Python 3.11 or newer** from python.org. Tick **"Add Python to PATH"** during the installation. Check with `python --version`.
2. **Visual Studio Code** from code.visualstudio.com, with the **Python** extension by Microsoft.
3. **Wireshark** from wireshark.org. Accept the **Npcap** installation. Keep loopback support ticked.
4. Open the `CampusConnect_PartB` folder in VS Code and open a terminal (**Terminal → New Terminal**).
5. Create and activate the virtual environment:

```
python -m venv venv
venv\Scripts\activate
```

If PowerShell says "running scripts is disabled", run this once in the same terminal and activate again:

```
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
```

6. Install the dependency (only Flask is needed):

```
pip install -r requirements.txt
```

## 8. Running the application

Run these on the **server laptop**, in two terminals (each with `(venv)` showing, inside `CampusConnect_PartB`).

**Terminal 1: TCP chat server**

```
python -m server.tcp_server
```

Expected: `[SERVER] Listening on 0.0.0.0:5048 (TCP). Press Ctrl+C to stop.`

**Terminal 2: Flask web application**

```
python app.py
```

Expected: `Running on http://127.0.0.1:5000`

Open `http://127.0.0.1:5000/` in a browser on the server laptop. Stop either program with **Ctrl + C**. Start the TCP server before logging in.

## 9. Server IP configuration and connecting other laptops

1. On the server laptop, open Command Prompt and run:

```
ipconfig
```

2. Under **Wireless LAN adapter Wi-Fi**, read the **IPv4 Address**. This is the `<SERVER_IP>` used below. It can change when the laptop reconnects to the network, so check it again before every demo.
3. Allow the ports through the firewall (section 10) and test connectivity (section 11).
4. On Laptop 2 and Laptop 3, open a browser and go to:

```
http://<SERVER_IP>:5000
```

5. Each person registers once, then logs in with the same username and PIN next time.

### Optional: clients that run their own Flask (distributed demo)

By default only the server laptop runs Flask, so the traffic on port 5048 stays inside the server laptop. To let the 5048 traffic cross the Wi-Fi network between laptops:

1. Copy the project to Laptop 2 and install it as in section 7.
2. On Laptop 2, in `config.py`, set `BRIDGE_TARGET_HOST = "<SERVER_IP>"` (the real IP of the server laptop).
3. On Laptop 2, run only `python app.py` and open `http://127.0.0.1:5000`. The TCP server runs only on the server laptop.
4. On the server laptop, allow port 5048 through the firewall as well.

## 10. Windows Firewall (on the server laptop)

The first time Python runs, Windows may show a firewall popup. Click **Allow access**. If the popup was missed, open **PowerShell as Administrator** and run:

```
New-NetFirewallRule -DisplayName "CampusConnect Flask 5000" -Direction Inbound -Protocol TCP -LocalPort 5000 -Action Allow
New-NetFirewallRule -DisplayName "CampusConnect TCP 5048" -Direction Inbound -Protocol TCP -LocalPort 5048 -Action Allow
```

Port 5048 only needs to be open for the optional distributed demo. To remove the rules after the demo:

```
Remove-NetFirewallRule -DisplayName "CampusConnect Flask 5000"
Remove-NetFirewallRule -DisplayName "CampusConnect TCP 5048"
```

## 11. Network connectivity testing

Run these on a **client laptop**, with the server laptop running both programs:

```
ping <SERVER_IP>
Test-NetConnection <SERVER_IP> -Port 5000
```

- `TcpTestSucceeded : True` means the web port is reachable. Open `http://<SERVER_IP>:5000` in the browser.
- `ping` can fail even when the port works, because Windows blocks ping by default. The `Test-NetConnection` result is the one that matters.

**If it fails:**

1. Check that `http://127.0.0.1:5000` works on the server laptop itself. If not, the problem is the application, not the network.
2. Check that both laptops show an IPv4 address in the same range (for example the same first three numbers) with `ipconfig`.
3. Check the firewall rule from section 10.
4. If everything above is fine and the laptops still cannot reach each other, **eduroam probably has client isolation** (devices on the same Wi-Fi are blocked from talking to each other). This is a limit of the network, not a bug. Without changing the project, use a different network for the demo, such as a phone hotspot, a personal router, or a wired switch.

## 12. Using the chat

1. **Register** (first time): username, PIN, and the same PIN again in Confirm PIN.
2. **Login** (next times): the same username and PIN. Usernames are not case sensitive (`ali` logs in as `Ali`).
3. Open **Campus Group** for the public chat, or click a person to open a private chat. On a phone, tap a chat to open it and use the **←** button to go back.
4. Hover over a message (or look under it on a phone) for **Delete for me** and, for your own messages, **Delete for everyone**.
5. Press **Disconnect** to leave. Others see you as offline with a last seen time.

## 13. Message format (TCP, newline-delimited JSON)

Client to server:

| Message | Meaning |
|---|---|
| `{"type":"join","mode":"register","username":"Ali","pin":"1234"}` | Create an account and join (`"mode":"login"` to log in) |
| `{"type":"public","message":"Hello"}` | Public message |
| `{"type":"private","to":"Sara","message":"Hi"}` | Private message |
| `{"type":"users"}` | Ask for the member list |
| `{"type":"delete_me","id":"..."}` | Hide a message for me only |
| `{"type":"delete_all","id":"..."}` | Delete my own message for everyone |
| `{"type":"leave"}` | Leave the chat |

Server to client: `join_ok`, `history`, `public`, `private`, `user_joined`, `user_left`, `users`, `message_deleted`, `error`.

## 14. Testing

### Automatic tests

```
python -m unittest tests.test_chat -v
```

The tests start their own server on a free port with a temporary data folder, so they do not touch port 5048 or the real `data` folder. They cover joining, usernames and PINs, login, public and private messages, offline private messages, invalid messages, split and combined TCP messages, join and leave notices, unexpected disconnects, server shutdown, and both kinds of delete.

### Manual test checklist

Fill in the result column during the demo.

| No. | Test | How | Result |
|---|---|---|---|
| 1 | Server startup | `python -m server.tcp_server` shows the Listening message | |
| 2 | Flask startup | `python app.py` shows port 5000 | |
| 3 | Local browser connection | Register and log in at `http://127.0.0.1:5000` | |
| 4 | Second laptop connection | Open `http://<SERVER_IP>:5000` on Laptop 2 | |
| 5 | Third laptop connection | Open `http://<SERVER_IP>:5000` on Laptop 3 | |
| 6 | Public messaging | Send a message in Campus Group, all users see it | |
| 7 | Private messaging | Send in a private chat, only those two see it | |
| 8 | Online user updates | Members show online and offline with last seen | |
| 9 | Client disconnection | Click Disconnect or close a tab, others see "went offline" | |
| 10 | Duplicate usernames | Register an existing name, an error is shown | |
| 11 | Network failure | Stop the TCP server with Ctrl+C, the page shows the friendly "chat server went offline" message | |

## 15. Wireshark analysis

### Choosing the interface

- **Default setup (one Flask on the server laptop):** the chat traffic on port 5048 goes from Flask to the TCP server **inside the server laptop**. On the server laptop, capture on **"Adapter for loopback traffic capture"** (installed by Npcap). The Wi-Fi interface will not show it.
- **Optional distributed setup (section 9):** capture on the **Wi-Fi** interface of the server laptop or of Laptop 2.
- **Browser traffic to Flask (port 5000)** from another laptop crosses the Wi-Fi network. Capture it on the **Wi-Fi** interface.

### Capture and filter

1. Start Wireshark, double-click the correct interface, and start the capture.
2. Enter this exact display filter and press Enter:

```
tcp.port == 5048
```

3. Register or log in from a browser, send some messages, and disconnect.

### What to look for

| Stage | What you see |
|---|---|
| Connection establishment | Three packets: **SYN**, **SYN-ACK** (`[SYN, ACK]`), **ACK**. A new handshake appears each time a user logs in. |
| Message exchange | Packets with **PSH, ACK** carrying the JSON lines. Right-click one and choose **Follow → TCP Stream** to read the messages. |
| Acknowledgements | Every data packet is answered with an **ACK**, which is how TCP guarantees delivery. |
| Connection termination | **FIN, ACK** from one side, **ACK** and **FIN, ACK** from the other side, then a final **ACK**, when a user disconnects. |

The chat travels as plain text and is not encrypted, so the JSON messages are readable in the capture. The PIN is visible in the join message for the same reason.

### Browser to Flask (separate connection)

The browser talks to Flask on a different TCP connection. Use this filter to see it:

```
tcp.port == 5000
```

You will see the one-second polling requests (HTTP) here, not on port 5048.

## 16. Saved data

The server saves data in the `data` folder, created automatically when the first account is registered:

| File | Content |
|---|---|
| `data/accounts.json` | Usernames, salted PIN hashes, last seen times |
| `data/history.json` | The newest 1000 public and private messages (the limit is `MAX_HISTORY_MESSAGES` in `config.py`) |

Messages deleted for everyone stay in `history.json` with `"deleted": true`. Messages deleted for one user have a `"hidden_for"` list. Deleting the `data` folder removes all accounts and chats.

## 17. Known limitations

- **eduroam client isolation** can stop laptops from reaching each other (section 11).
- The server laptop's IP address can change after reconnecting to Wi-Fi.
- The 4-digit PIN is a simple lab login, not strong security. Traffic is not encrypted (no TLS), and stored messages are plain text in `history.json`.
- The browser polls once per second, so messages can arrive up to about one second late.
- If a browser tab stops polling for 30 seconds (for example a phone with the screen off), the bridge closes that session and the user must log in again.
- Unread badges are not saved on the server and reset when the page is reloaded.
- Flask runs its built-in development server, which is fine for a lab demo but not for production.
- Only text messages are supported (no files, pictures, voice or video).

## 18. Troubleshooting

| Problem | Likely cause and fix |
|---|---|
| "The chat server is not running right now" | Start `python -m server.tcp_server` first |
| "Could not start on port 5048" | Another copy of the server is already running. Close it, then start again |
| `ImportError: cannot import name ...` | A file was not pasted or saved correctly. Re-paste the file and press Ctrl + S |
| Page looks old after an update | Press **Ctrl + F5** in every tab and device |
| Other laptop cannot open the page | Firewall rule, wrong IP, or client isolation (section 11) |
| Cannot activate `venv` | Run `Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass` first |
| Wireshark shows nothing on `tcp.port == 5048` | Capture on the loopback adapter (default setup) and restart the capture before logging in |