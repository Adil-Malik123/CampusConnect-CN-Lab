// static/js/chat.js
// Browser side of CampusConnect. Plain JavaScript, no frameworks.
// It talks only to Flask (port 5000). Flask talks to the TCP server (port 5048).

(function () {
    "use strict";

    var POLL_INTERVAL_MS = 1000;      // ask for new messages every second
    var MAX_POLL_FAILURES = 3;        // give up after 3 failed polls in a row
    var REFRESH_MS = 60000;           // refresh "last seen" texts every minute
    var PIN_LENGTH = 4;
    var COLOR_COUNT = 6;              // number of avatar and name colours in the CSS
    var GROUP_KEY = "group";
    var GROUP_NAME = "Campus Group";
    var MONTHS = ["January", "February", "March", "April", "May", "June", "July",
                  "August", "September", "October", "November", "December"];

    // Friendly texts
    var TEXT_DELETED_BY_OTHER = "This message was deleted";
    var TEXT_DELETED_BY_ME = "You deleted this message";
    var TEXT_CHAT_SERVER_OFF =
        "The chat server is not running right now. Please ask the server laptop to start it, then try again.";
    var TEXT_CHAT_SERVER_LOST = "The chat server went offline. Please try again in a moment.";
    var TEXT_WEB_SERVER_OFF =
        "Cannot reach the website. Please check your network and that the server laptop is running, then try again.";
    var TEXT_SESSION_ENDED = "Your session has ended. Please log in again.";

    // ---------- page elements ----------
    var statusBox = document.getElementById("connection-status");
    var loginSection = document.getElementById("login-section");
    var tabLogin = document.getElementById("tab-login");
    var tabRegister = document.getElementById("tab-register");
    var authTitle = document.getElementById("auth-title");
    var loginForm = document.getElementById("login-form");
    var usernameInput = document.getElementById("username-input");
    var pinInput = document.getElementById("pin-input");
    var confirmPinGroup = document.getElementById("confirm-pin-group");
    var confirmPinInput = document.getElementById("confirm-pin-input");
    var connectButton = document.getElementById("connect-button");
    var loginHint = document.getElementById("login-hint");
    var loginError = document.getElementById("login-error");
    var chatSection = document.getElementById("chat-section");
    var meAvatar = document.getElementById("me-avatar");
    var meName = document.getElementById("me-name");
    var usersList = document.getElementById("users-list");
    var disconnectButton = document.getElementById("disconnect-button");
    var backButton = document.getElementById("back-button");
    var chatAvatar = document.getElementById("chat-avatar");
    var chatTitle = document.getElementById("chat-title");
    var chatSubtitle = document.getElementById("chat-subtitle");
    var messagesBox = document.getElementById("messages");
    var messageForm = document.getElementById("message-form");
    var messageInput = document.getElementById("message-input");
    var sendButton = document.getElementById("send-button");

    // ---------- state ----------
    var authMode = "login";        // "login" or "register"
    var sessionId = null;
    var myUsername = "";
    var myLastSeen = null;         // when I last left (used to count unread messages)
    var nextIndex = 0;
    var pollTimer = null;
    var pollFailures = 0;
    var currentMembers = [];       // [{username, online, last_seen}]
    var conversations = {};        // key -> { key, name, entries: [], unread: 0 }
    var entryById = {};            // message id -> entry
    var boxById = {};              // message id -> its box (open conversation only)
    var activeKey = GROUP_KEY;     // the open conversation
    var renderedDay = "";          // day of the last item drawn in the open conversation

    // ---------- time helpers ----------
    function pad(number) {
        return String(number).padStart(2, "0");
    }

    // Time with AM/PM, for example 3:07 PM.
    function clockText(date) {
        var hours = date.getHours();
        var suffix = hours >= 12 ? "PM" : "AM";
        hours = hours % 12;
        if (hours === 0) {
            hours = 12;
        }
        return hours + ":" + pad(date.getMinutes()) + " " + suffix;
    }

    function startOfDay(date) {
        return new Date(date.getFullYear(), date.getMonth(), date.getDate());
    }

    function dayKey(date) {
        return date.getFullYear() + "-" + date.getMonth() + "-" + date.getDate();
    }

    // "Today", "Yesterday" or "02 November" (the year is added for older years).
    function dayLabel(date) {
        var days = Math.round((startOfDay(new Date()) - startOfDay(date)) / 86400000);
        if (days === 0) {
            return "Today";
        }
        if (days === 1) {
            return "Yesterday";
        }
        var label = pad(date.getDate()) + " " + MONTHS[date.getMonth()];
        if (date.getFullYear() !== new Date().getFullYear()) {
            label += " " + date.getFullYear();
        }
        return label;
    }

    // Turns the server's UTC time text into a local Date (now if missing).
    function parseTime(isoText) {
        var date = isoText ? new Date(isoText) : new Date();
        return isNaN(date.getTime()) ? new Date() : date;
    }

    function formatLastSeen(isoText) {
        if (!isoText) {
            return "Offline";
        }
        var date = new Date(isoText);
        if (isNaN(date.getTime())) {
            return "Offline";
        }
        var label = dayLabel(date);
        if (label === "Today") {
            return "Last seen today at " + clockText(date);
        }
        if (label === "Yesterday") {
            return "Last seen yesterday at " + clockText(date);
        }
        return "Last seen " + label + " at " + clockText(date);
    }

    // ---------- other helpers ----------
    function setStatus(text, cssClass) {
        statusBox.textContent = text;
        statusBox.className = "status " + cssClass;
    }

    function colorIndex(name) {
        var total = 0;
        for (var i = 0; i < name.length; i += 1) {
            total += name.charCodeAt(i);
        }
        return total % COLOR_COUNT;
    }

    // Replaces technical errors with friendly ones.
    function friendlyError(text) {
        var lower = String(text || "").toLowerCase();
        if (lower.indexOf("cannot reach the chat server") !== -1 ||
            lower.indexOf("could not join the chat server") !== -1) {
            return TEXT_CHAT_SERVER_OFF;
        }
        if (lower.indexOf("session not found") !== -1) {
            return TEXT_SESSION_ENDED;
        }
        return text;
    }

    // Sends JSON to Flask and returns the JSON answer.
    function requestJson(url, method, body) {
        var options = { method: method, headers: {} };
        if (body !== undefined) {
            options.headers["Content-Type"] = "application/json";
            options.body = JSON.stringify(body);
        }
        return fetch(url, options).then(function (response) {
            return response.json();
        });
    }

    // ---------- login and register tabs ----------
    function setAuthMode(mode) {
        authMode = mode;
        var isRegister = mode === "register";

        tabLogin.classList.toggle("active", !isRegister);
        tabRegister.classList.toggle("active", isRegister);
        tabLogin.setAttribute("aria-selected", String(!isRegister));
        tabRegister.setAttribute("aria-selected", String(isRegister));

        confirmPinGroup.hidden = !isRegister;
        confirmPinInput.required = isRegister;
        authTitle.textContent = isRegister ? "Create your account" : "Login to the chat";
        connectButton.textContent = isRegister ? "Register" : "Login";
        loginHint.textContent = isRegister
            ? "Choose a username with at least 2 letters and a 4 digit PIN. Remember them to log in next time."
            : "First time here? Open the Register tab and create a PIN.";

        pinInput.value = "";
        confirmPinInput.value = "";
        loginError.textContent = "";
    }

    tabLogin.addEventListener("click", function () {
        setAuthMode("login");
    });
    tabRegister.addEventListener("click", function () {
        setAuthMode("register");
    });

    // PIN boxes accept digits only.
    function keepDigitsOnly(input) {
        input.addEventListener("input", function () {
            input.value = input.value.replace(/[^0-9]/g, "").slice(0, PIN_LENGTH);
        });
    }
    keepDigitsOnly(pinInput);
    keepDigitsOnly(confirmPinInput);

    // ---------- conversations (group chat and one chat per person) ----------
    function getConversation(key, name) {
        if (!conversations[key]) {
            conversations[key] = { key: key, name: name || key, entries: [], unread: 0 };
        } else if (name && key !== GROUP_KEY) {
            conversations[key].name = name;
        }
        return conversations[key];
    }

    function otherNameInEntry(entry) {
        return entry.from === myUsername ? entry.to : entry.from;
    }

    function keyForEntry(entry) {
        if (entry.type !== "private") {
            return GROUP_KEY;
        }
        return otherNameInEntry(entry).toLowerCase();
    }

    function findMember(name) {
        var lower = String(name).toLowerCase();
        for (var i = 0; i < currentMembers.length; i += 1) {
            if (currentMembers[i].username.toLowerCase() === lower) {
                return currentMembers[i];
            }
        }
        return null;
    }

    // ---------- drawing messages ----------
    function scrollToBottom() {
        messagesBox.scrollTop = messagesBox.scrollHeight;
    }

    function deletedText(entry) {
        return entry.from === myUsername ? TEXT_DELETED_BY_ME : TEXT_DELETED_BY_OTHER;
    }

    // Sends a delete request. The page changes when the server confirms it.
    function sendDelete(kind, messageId) {
        if (sessionId === null) {
            return;
        }
        requestJson("/api/send", "POST", { session_id: sessionId, type: kind, id: messageId })
            .then(function (data) {
                if (!data.ok) {
                    addSystemEntry(activeKey, data.error || "Could not delete the message.", "error");
                }
            })
            .catch(function () {
                addSystemEntry(activeKey, "Cannot reach the website right now.", "error");
            });
    }

    function buildActions(entry, isOwn) {
        var actions = document.createElement("div");
        actions.className = "message-actions";

        var deleteForMe = document.createElement("button");
        deleteForMe.type = "button";
        deleteForMe.className = "link-button delete-me";
        deleteForMe.textContent = "Delete for me";
        deleteForMe.addEventListener("click", function () {
            sendDelete("delete_me", entry.id);
        });
        actions.appendChild(deleteForMe);

        // Only the sender can delete a message for everyone.
        if (isOwn) {
            var deleteForAll = document.createElement("button");
            deleteForAll.type = "button";
            deleteForAll.className = "link-button delete-all";
            deleteForAll.textContent = "Delete for everyone";
            deleteForAll.addEventListener("click", function () {
                if (window.confirm("Delete this message for everyone?")) {
                    sendDelete("delete_all", entry.id);
                }
            });
            actions.appendChild(deleteForAll);
        }
        return actions;
    }

    function drawDateSeparator(date) {
        var separator = document.createElement("div");
        separator.className = "date-separator";
        separator.textContent = dayLabel(date);
        messagesBox.appendChild(separator);
    }

    function drawNotice(entry) {
        var notice = document.createElement("div");
        notice.className = "notice notice-" + entry.kind;
        notice.textContent = entry.text;
        messagesBox.appendChild(notice);
    }

    // textContent is used everywhere, so a user can never inject HTML.
    function drawMessage(entry) {
        var isOwn = entry.from === myUsername;
        var box = document.createElement("div");
        box.className = "message " + (isOwn ? "message-own" : "message-other");

        // In the group chat, show who wrote each message.
        if (activeKey === GROUP_KEY && !isOwn) {
            var name = document.createElement("span");
            name.className = "message-meta name-" + colorIndex(entry.from);
            name.textContent = entry.from;
            box.appendChild(name);
        }

        var body = document.createElement("span");
        body.className = "message-body";
        if (entry.deleted) {
            body.textContent = deletedText(entry);
            box.classList.add("message-deleted");
        } else {
            body.textContent = entry.message;
        }
        box.appendChild(body);

        var time = document.createElement("span");
        time.className = "message-time";
        time.textContent = clockText(entry.when);
        box.appendChild(time);

        if (entry.id) {
            boxById[entry.id] = box;
            if (!entry.deleted) {
                box.appendChild(buildActions(entry, isOwn));
            }
        }

        messagesBox.appendChild(box);
    }

    // Draws one entry in the open conversation, with a date divider when the day changes.
    function appendToScreen(entry) {
        var day = dayKey(entry.when);
        if (day !== renderedDay) {
            drawDateSeparator(entry.when);
            renderedDay = day;
        }
        if (entry.type === "system") {
            drawNotice(entry);
        } else {
            drawMessage(entry);
        }
        scrollToBottom();
    }

    // Draws the whole open conversation again (used when switching chats).
    function renderMessages(keepScroll) {
        var previousScroll = messagesBox.scrollTop;
        messagesBox.classList.add("no-anim");     // old messages should not animate again
        messagesBox.innerHTML = "";
        boxById = {};
        renderedDay = "";

        getConversation(activeKey).entries.forEach(function (entry) {
            appendToScreen(entry);
        });

        if (keepScroll) {
            messagesBox.scrollTop = previousScroll;
        } else {
            scrollToBottom();
        }
        window.setTimeout(function () {
            messagesBox.classList.remove("no-anim");
        }, 60);
    }

    // ---------- adding messages ----------
    function countsAsUnread(entry, fromHistory) {
        if (entry.from === myUsername || entry.deleted) {
            return false;
        }
        if (!fromHistory) {
            return true;                              // a live message
        }
        return myLastSeen !== null && entry.when > myLastSeen;   // arrived while I was away
    }

    function addEntry(entry, fromHistory) {
        if (entry.id && entryById[entry.id]) {
            return;                                   // already shown
        }
        entry.when = parseTime(entry.time);

        var key = keyForEntry(entry);
        var conversation = getConversation(
            key,
            entry.type === "private" ? otherNameInEntry(entry) : GROUP_NAME
        );
        conversation.entries.push(entry);
        if (entry.id) {
            entryById[entry.id] = entry;
        }

        if (key === activeKey) {
            appendToScreen(entry);
        } else if (countsAsUnread(entry, fromHistory)) {
            conversation.unread += 1;
            renderMembers();
        }
    }

    // Notices such as "Sara is online." or errors. They are not saved on the server.
    function addSystemEntry(key, text, kind) {
        var conversation = getConversation(key, key === GROUP_KEY ? GROUP_NAME : undefined);
        var entry = {
            type: "system",
            kind: kind,
            text: text,
            time: new Date().toISOString(),
            when: new Date()
        };
        conversation.entries.push(entry);
        if (key === activeKey) {
            appendToScreen(entry);
        }
    }

    // The server confirmed a delete.
    function handleMessageDeleted(message) {
        var entry = entryById[message.id];
        if (!entry) {
            return;
        }

        if (message.scope === "me") {
            var conversation = getConversation(keyForEntry(entry));
            conversation.entries = conversation.entries.filter(function (item) {
                return item !== entry;
            });
            delete entryById[message.id];
            if (keyForEntry(entry) === activeKey) {
                renderMessages(true);                 // redraw so date dividers stay correct
            }
            return;
        }

        // Deleted for everyone: show the "deleted" placeholder.
        entry.deleted = true;
        var box = boxById[message.id];
        if (box) {
            var actions = box.querySelector(".message-actions");
            if (actions) {
                actions.remove();
            }
            var body = box.querySelector(".message-body");
            if (body) {
                body.textContent = deletedText(entry);
            }
            box.classList.add("message-deleted");
        }
    }

    // ---------- chats list and header ----------
    function setMeInfo() {
        meName.textContent = myUsername;
        meAvatar.className = "member-avatar avatar-" + colorIndex(myUsername);
        meAvatar.textContent = myUsername.charAt(0).toUpperCase();
    }

    function buildChatRow(key, avatarClass, avatarText, nameText, statusText, presence, unread) {
        var item = document.createElement("li");
        item.className = "member" + (key === activeKey ? " active" : "");
        item.tabIndex = 0;
        item.setAttribute("role", "button");

        var avatar = document.createElement("span");
        avatar.className = "member-avatar " + avatarClass;
        avatar.textContent = avatarText;
        if (presence !== null) {
            var dot = document.createElement("span");
            dot.className = "member-dot " + (presence ? "dot-online" : "dot-offline");
            avatar.appendChild(dot);
        }

        var info = document.createElement("span");
        info.className = "member-info";
        var name = document.createElement("span");
        name.className = "member-name";
        name.textContent = nameText;
        var state = document.createElement("span");
        state.className = "member-status";
        state.textContent = statusText;
        info.appendChild(name);
        info.appendChild(state);

        item.appendChild(avatar);
        item.appendChild(info);

        if (unread > 0) {
            var badge = document.createElement("span");
            badge.className = "unread-badge";
            badge.textContent = unread > 99 ? "99+" : String(unread);
            item.appendChild(badge);
        }

        item.addEventListener("click", function () {
            openChat(key);
        });
        item.addEventListener("keydown", function (event) {
            if (event.key === "Enter" || event.key === " ") {
                event.preventDefault();
                openChat(key);
            }
        });
        return item;
    }

    function renderMembers() {
        usersList.innerHTML = "";

        var onlineCount = currentMembers.filter(function (member) {
            return member.online;
        }).length;
        var group = getConversation(GROUP_KEY, GROUP_NAME);
        usersList.appendChild(
            buildChatRow(GROUP_KEY, "avatar-group", "\uD83D\uDC65", GROUP_NAME,
                         onlineCount + " online", null, group.unread)
        );

        currentMembers.forEach(function (member) {
            if (member.username === myUsername) {
                return;
            }
            var key = member.username.toLowerCase();
            var conversation = getConversation(key, member.username);
            usersList.appendChild(
                buildChatRow(
                    key,
                    "avatar-" + colorIndex(member.username),
                    member.username.charAt(0).toUpperCase(),
                    member.username,
                    member.online ? "Online" : formatLastSeen(member.last_seen),
                    member.online,
                    conversation.unread
                )
            );
        });
    }

    function renderChatHeader() {
        var conversation = getConversation(activeKey);

        if (activeKey === GROUP_KEY) {
            var onlineCount = currentMembers.filter(function (member) {
                return member.online;
            }).length;
            chatAvatar.className = "member-avatar avatar-group";
            chatAvatar.textContent = "\uD83D\uDC65";
            chatTitle.textContent = GROUP_NAME;
            chatSubtitle.textContent = currentMembers.length + " members \u00B7 " + onlineCount + " online";
            messageInput.placeholder = "Message the group";
            return;
        }

        var member = findMember(conversation.name);
        var isOnline = member !== null && member.online;
        chatAvatar.className = "member-avatar avatar-" + colorIndex(conversation.name);
        chatAvatar.textContent = conversation.name.charAt(0).toUpperCase();
        chatTitle.textContent = conversation.name;
        chatSubtitle.textContent = isOnline ? "Online" : (member ? formatLastSeen(member.last_seen) : "Offline");
        messageInput.placeholder = isOnline
            ? "Message " + conversation.name
            : conversation.name + " is offline. They will see your message when they log in.";
    }

    function openChat(key) {
        if (!conversations[key]) {
            return;
        }
        activeKey = key;
        conversations[key].unread = 0;
        renderChatHeader();
        renderMessages(false);
        renderMembers();
        chatSection.classList.add("show-chat");       // on phones: show the conversation
        if (window.matchMedia && window.matchMedia("(hover: hover)").matches) {
            messageInput.focus();
        }
    }

    backButton.addEventListener("click", function () {
        chatSection.classList.remove("show-chat");    // on phones: back to the chats list
    });

    // Uses the full member list when the server sent it, otherwise the online names.
    function updateMembers(message) {
        if (Array.isArray(message.members)) {
            currentMembers = message.members;
        } else if (Array.isArray(message.users)) {
            currentMembers = message.users.map(function (name) {
                return { username: name, online: true, last_seen: null };
            });
        } else {
            return;
        }
        renderMembers();
        renderChatHeader();
    }

    setInterval(function () {
        if (sessionId !== null) {
            renderMembers();      // keeps the "last seen" texts fresh
            renderChatHeader();
        }
    }, REFRESH_MS);

    // ---------- handling one message from the server ----------
    function handleServerMessage(message) {
        switch (message.type) {
            case "join_ok":
                myUsername = message.username;   // the name exactly as it was registered
                var me = (message.members || []).filter(function (member) {
                    return member.username === message.username;
                })[0];
                myLastSeen = me && me.last_seen ? new Date(me.last_seen) : null;
                setMeInfo();
                setStatus("Connected as " + myUsername, "status-online");
                updateMembers(message);
                break;

            case "history":
                if (message.entry) {
                    addEntry(message.entry, true);
                }
                break;

            case "public":
            case "private":
                addEntry(message, false);
                break;

            case "message_deleted":
                handleMessageDeleted(message);
                break;

            case "user_joined":
                addSystemEntry(GROUP_KEY, message.username + " is online.", "info");
                updateMembers(message);
                break;

            case "user_left":
                addSystemEntry(GROUP_KEY, message.username + " went offline.", "info");
                updateMembers(message);
                break;

            case "users":
                updateMembers(message);
                break;

            case "error":
                addSystemEntry(activeKey, message.message, "error");
                break;

            case "disconnected":
                backToLogin(TEXT_CHAT_SERVER_LOST);
                break;

            default:
                break;   // ignore unknown message types
        }
    }

    // ---------- polling ----------
    function schedulePoll() {
        pollTimer = setTimeout(pollOnce, POLL_INTERVAL_MS);
    }

    function pollOnce() {
        if (sessionId === null) {
            return;
        }

        var url = "/api/poll?session_id=" + encodeURIComponent(sessionId) + "&since=" + nextIndex;
        requestJson(url, "GET")
            .then(function (data) {
                if (sessionId === null) {
                    return;   // user disconnected while the request was running
                }
                if (!data.ok) {
                    backToLogin(friendlyError(data.error) || TEXT_SESSION_ENDED);
                    return;
                }

                pollFailures = 0;
                nextIndex = data.next;
                data.messages.forEach(function (message) {
                    if (sessionId !== null) {
                        handleServerMessage(message);
                    }
                });

                if (sessionId !== null) {
                    if (!data.connected) {
                        backToLogin(TEXT_CHAT_SERVER_LOST);
                    } else {
                        schedulePoll();
                    }
                }
            })
            .catch(function () {
                if (sessionId === null) {
                    return;
                }
                pollFailures += 1;
                if (pollFailures >= MAX_POLL_FAILURES) {
                    backToLogin(TEXT_WEB_SERVER_OFF);
                } else {
                    setStatus("Reconnecting...", "status-connecting");
                    schedulePoll();
                }
            });
    }

    // ---------- switching screens ----------
    function resetChatState() {
        currentMembers = [];
        conversations = {};
        entryById = {};
        boxById = {};
        activeKey = GROUP_KEY;
        renderedDay = "";
        myLastSeen = null;
    }

    function showChat() {
        loginSection.hidden = true;
        chatSection.hidden = false;
        chatSection.classList.remove("show-chat");
        setMeInfo();
        setStatus("Connected as " + myUsername, "status-online");
        getConversation(GROUP_KEY, GROUP_NAME);
        renderMembers();
        renderChatHeader();
        renderMessages(false);
    }

    function backToLogin(reason) {
        clearTimeout(pollTimer);
        sessionId = null;
        myUsername = "";
        nextIndex = 0;
        pollFailures = 0;
        resetChatState();

        chatSection.hidden = true;
        loginSection.hidden = false;
        connectButton.disabled = false;
        usersList.innerHTML = "";
        messagesBox.innerHTML = "";
        pinInput.value = "";
        confirmPinInput.value = "";
        setStatus("Disconnected", "status-offline");
        loginError.textContent = reason || "";
    }

    // ---------- login or register ----------
    loginForm.addEventListener("submit", function (event) {
        event.preventDefault();

        var username = usernameInput.value.trim();
        var pin = pinInput.value;
        var confirmPin = confirmPinInput.value;

        // Quick checks here; the TCP server checks everything again.
        if (username === "") {
            loginError.textContent = "Please enter a username.";
            return;
        }
        if ((username.match(/[A-Za-z]/g) || []).length < 2) {
            loginError.textContent = "Username must contain at least 2 letters.";
            return;
        }
        if (!/^[0-9]{4}$/.test(pin)) {
            loginError.textContent = "PIN must be exactly " + PIN_LENGTH + " digits.";
            return;
        }
        if (authMode === "register" && pin !== confirmPin) {
            loginError.textContent = "PIN and Confirm PIN do not match.";
            return;
        }

        loginError.textContent = "";
        connectButton.disabled = true;
        setStatus("Connecting...", "status-connecting");

        var body = { mode: authMode, username: username, pin: pin };
        if (authMode === "register") {
            body.confirm_pin = confirmPin;
        }

        requestJson("/api/connect", "POST", body)
            .then(function (data) {
                if (!data.ok) {
                    connectButton.disabled = false;
                    setStatus("Disconnected", "status-offline");
                    loginError.textContent = friendlyError(data.error) || "Could not connect.";
                    return;
                }

                sessionId = data.session_id;
                myUsername = username;       // replaced by the real name on join_ok
                nextIndex = 0;
                pollFailures = 0;
                resetChatState();
                pinInput.value = "";
                confirmPinInput.value = "";
                showChat();
                pollOnce();   // first poll delivers join_ok and the saved history
            })
            .catch(function () {
                connectButton.disabled = false;
                setStatus("Disconnected", "status-offline");
                loginError.textContent = TEXT_WEB_SERVER_OFF;
            });
    });

    // ---------- send ----------
    messageForm.addEventListener("submit", function (event) {
        event.preventDefault();
        if (sessionId === null) {
            return;
        }

        var text = messageInput.value.trim();
        if (text === "") {
            return;
        }

        // The open conversation decides who gets the message.
        var body = { session_id: sessionId, message: text };
        if (activeKey === GROUP_KEY) {
            body.type = "public";
        } else {
            body.type = "private";
            body.to = getConversation(activeKey).name;
        }

        sendButton.disabled = true;
        requestJson("/api/send", "POST", body)
            .then(function (data) {
                if (data.ok) {
                    messageInput.value = "";
                } else {
                    addSystemEntry(activeKey, data.error || "Could not send the message.", "error");
                }
            })
            .catch(function () {
                addSystemEntry(activeKey, "Cannot reach the website right now.", "error");
            })
            .then(function () {
                sendButton.disabled = false;
                messageInput.focus();
            });
    });

    // ---------- disconnect ----------
    disconnectButton.addEventListener("click", function () {
        var oldSession = sessionId;
        backToLogin("You disconnected.");
        if (oldSession !== null) {
            requestJson("/api/disconnect", "POST", { session_id: oldSession }).catch(function () {});
        }
    });

    // Tell Flask to disconnect if the tab or window is closed.
    window.addEventListener("pagehide", function () {
        if (sessionId !== null && navigator.sendBeacon) {
            var blob = new Blob([JSON.stringify({ session_id: sessionId })], {
                type: "application/json"
            });
            navigator.sendBeacon("/api/disconnect", blob);
        }
    });

    setAuthMode("login");
})();