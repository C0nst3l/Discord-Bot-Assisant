import { DiscordSDK } from "@discord/embedded-app-sdk";
import "./style.css";

const app = document.querySelector("#app");
const clientId = import.meta.env.VITE_DISCORD_CLIENT_ID;

let sdk;
let sessionToken;
let game;
let leaderboard;
let currentInput = "";
let activeScreen = "game";
let busy = false;
let notice = "";
let noticeIsError = false;

app.innerHTML = `
  <main class="shell">
    <header class="topbar">
      <a class="brand" href="#" aria-label="Mini Word home">
        <span class="brand-mark">M</span>
        <span>MINI WORD</span>
      </a>
      <nav class="tabs" aria-label="Activity pages">
        <button class="tab active" data-screen="game">Daily puzzle</button>
        <button class="tab" data-screen="leaderboard">Leaderboard</button>
      </nav>
      <span class="player-label" id="player-label">Discord Activity</span>
    </header>

    <section class="content">
      <div class="heading">
        <div>
          <p class="eyebrow">ASSISTANTMINI • DAILY WORD GAME</p>
          <h1 id="page-title">Mini Word</h1>
        </div>
        <span id="puzzle-date" class="date-label"></span>
      </div>
      <p id="notice" class="notice" role="status" aria-live="polite"></p>
      <section id="game-screen" class="game-screen">
        <p class="instructions">Guess the five-letter word in six tries.</p>
        <div id="board" class="board" aria-label="Six rows of five letter tiles"></div>
        <div id="keyboard" class="keyboard" aria-label="On-screen keyboard"></div>
        <p id="game-result" class="game-result" aria-live="polite"></p>
      </section>
      <section id="leaderboard-screen" class="leaderboard-screen" hidden>
        <p class="instructions">Server-wide all-time results. Only winning games count toward average guesses.</p>
        <div class="table-wrap">
          <table>
            <thead>
              <tr><th>#</th><th>Player</th><th>Wins</th><th>Avg. guesses</th></tr>
            </thead>
            <tbody id="leaderboard-rows"></tbody>
          </table>
        </div>
      </section>
    </section>
    <footer>One shared puzzle each day • Your results are saved for this server</footer>
  </main>
`;

const noticeElement = document.querySelector("#notice");
const boardElement = document.querySelector("#board");
const keyboardElement = document.querySelector("#keyboard");

function setNotice(text = "", isError = false) {
  notice = text;
  noticeIsError = isError;
  noticeElement.textContent = notice;
  noticeElement.classList.toggle("error", noticeIsError);
  noticeElement.classList.toggle("visible", Boolean(notice));
}

async function request(path, options = {}, authenticated = true) {
  const headers = new Headers(options.headers || {});
  if (options.body && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  if (authenticated && sessionToken) {
    headers.set("Authorization", `Bearer ${sessionToken}`);
  }

  const response = await fetch(path, {
    ...options,
    headers,
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(data.detail || `The server returned ${response.status}.`);
  }
  return data;
}

function renderBoard() {
  boardElement.replaceChildren();
  const savedGuesses = game?.guesses || [];
  const activeRow = savedGuesses.length;

  for (let rowIndex = 0; rowIndex < 6; rowIndex += 1) {
    const saved = savedGuesses[rowIndex];
    const word = saved?.word || (rowIndex === activeRow ? currentInput : "");
    const row = document.createElement("div");
    row.className = "board-row";
    row.setAttribute("aria-label", `Guess ${rowIndex + 1}`);

    for (let column = 0; column < 5; column += 1) {
      const tile = document.createElement("div");
      tile.className = "tile";
      tile.textContent = word[column] || "";
      if (saved?.results[column]) {
        tile.classList.add(saved.results[column]);
      } else if (word[column]) {
        tile.classList.add("filled");
      }
      row.append(tile);
    }
    boardElement.append(row);
  }

  const dateElement = document.querySelector("#puzzle-date");
  dateElement.textContent = game?.date
    ? new Date(`${game.date}T00:00:00Z`).toLocaleDateString(undefined, {
        month: "short",
        day: "numeric",
        timeZone: "UTC",
      })
    : "";

  const resultElement = document.querySelector("#game-result");
  resultElement.textContent = "";
  if (game?.completed) {
    resultElement.textContent = game.won
      ? `Solved in ${game.attempts} ${game.attempts === 1 ? "guess" : "guesses"}!`
      : `The word was ${game.answer}. Better luck tomorrow.`;
  }
}

const keyboardRows = ["QWERTYUIOP", "ASDFGHJKL", "ZXCVBNM"];

function renderKeyboard() {
  const resultByLetter = new Map();
  for (const guess of game?.guesses || []) {
    for (let index = 0; index < guess.word.length; index += 1) {
      const letter = guess.word[index];
      const result = guess.results[index];
      const previous = resultByLetter.get(letter);
      if (result === "correct" || (result === "present" && previous !== "correct")) {
        resultByLetter.set(letter, result);
      } else if (!previous) {
        resultByLetter.set(letter, result);
      }
    }
  }

  keyboardElement.replaceChildren();
  for (const rowLetters of keyboardRows) {
    const row = document.createElement("div");
    row.className = "keyboard-row";
    if (rowLetters.startsWith("ZX")) {
      row.append(makeKey("ENTER", "wide"));
    }
    for (const letter of rowLetters) {
      row.append(makeKey(letter, resultByLetter.get(letter) || ""));
    }
    if (rowLetters.startsWith("ZX")) {
      row.append(makeKey("⌫", "wide"));
    }
    keyboardElement.append(row);
  }
}

function makeKey(label, className = "") {
  const button = document.createElement("button");
  button.type = "button";
  button.className = `key ${className}`;
  button.textContent = label;
  button.disabled = busy || Boolean(game?.completed);
  button.setAttribute("aria-label", label === "⌫" ? "Backspace" : label);
  if (["correct", "present", "absent"].includes(className)) {
    button.classList.add(className);
  }
  button.addEventListener("click", () => handleKey(label));
  return button;
}

function render() {
  renderBoard();
  renderKeyboard();
  document.querySelector("#game-screen").hidden = activeScreen !== "game";
  document.querySelector("#leaderboard-screen").hidden =
    activeScreen !== "leaderboard";
  document.querySelector("#page-title").textContent =
    activeScreen === "game" ? "Mini Word" : "Server leaderboard";
  document.querySelectorAll(".tab").forEach((tab) => {
    tab.classList.toggle("active", tab.dataset.screen === activeScreen);
  });
  noticeElement.textContent = notice;
  noticeElement.classList.toggle("error", noticeIsError);
  noticeElement.classList.toggle("visible", Boolean(notice));
}

async function loadGame() {
  game = await request("/api/game");
  render();
}

async function loadLeaderboard() {
  leaderboard = await request("/api/leaderboard");
  const body = document.querySelector("#leaderboard-rows");
  body.replaceChildren();
  if (!leaderboard.entries.length) {
    const row = document.createElement("tr");
    const cell = document.createElement("td");
    cell.colSpan = 4;
    cell.className = "empty-state";
    cell.textContent = "No winning games recorded yet.";
    row.append(cell);
    body.append(row);
    return;
  }

  for (const entry of leaderboard.entries) {
    const row = document.createElement("tr");
    for (const value of [
      entry.rank,
      entry.display_name,
      entry.wins,
      entry.average_winning_attempts.toFixed(2),
    ]) {
      const cell = document.createElement("td");
      cell.textContent = String(value);
      row.append(cell);
    }
    body.append(row);
  }
}

async function submitGuess() {
  if (busy || game?.completed || currentInput.length !== 5) {
    return;
  }
  busy = true;
  setNotice("");
  render();
  try {
    await request("/api/game/guess", {
      method: "POST",
      body: JSON.stringify({ guess: currentInput }),
    });
    currentInput = "";
    await loadGame();
    if (game.completed) {
      setNotice(game.won ? "Puzzle solved!" : `Today's word: ${game.answer}`);
    }
  } catch (error) {
    setNotice(error.message, true);
  } finally {
    busy = false;
    render();
  }
}

function handleKey(key) {
  if (busy || game?.completed) {
    return;
  }
  if (key === "ENTER") {
    void submitGuess();
  } else if (key === "⌫" || key === "BACKSPACE") {
    currentInput = currentInput.slice(0, -1);
    render();
  } else if (/^[A-Z]$/.test(key) && currentInput.length < 5) {
    currentInput += key;
    render();
  }
}

async function connectActivity() {
  if (!clientId) {
    throw new Error("The Activity client ID is not configured.");
  }

  sdk = new DiscordSDK(clientId);
  await sdk.ready();
  if (!sdk.guildId) {
    throw new Error("Launch this Activity from a server to play its daily puzzle.");
  }

  const { code } = await sdk.commands.authorize({
    client_id: clientId,
    response_type: "code",
    state: crypto.randomUUID(),
    prompt: "none",
    scope: ["identify"],
  });

  const auth = await request(
    "/api/auth",
    {
      method: "POST",
      body: JSON.stringify({ code, guild_id: sdk.guildId }),
    },
    false,
  );
  await sdk.commands.authenticate({
    access_token: auth.discord_access_token,
  });
  sessionToken = auth.session_token;
  document.querySelector("#player-label").textContent = auth.display_name;
}

document.querySelectorAll(".tab").forEach((tab) => {
  tab.addEventListener("click", async () => {
    activeScreen = tab.dataset.screen;
    setNotice("");
    render();
    if (activeScreen === "leaderboard") {
      try {
        await loadLeaderboard();
      } catch (error) {
        setNotice(error.message, true);
      }
    }
  });
});

document.addEventListener("keydown", (event) => {
  if (event.ctrlKey || event.metaKey || event.altKey) {
    return;
  }
  if (event.key === "Enter") {
    event.preventDefault();
    handleKey("ENTER");
  } else if (event.key === "Backspace") {
    event.preventDefault();
    handleKey("BACKSPACE");
  } else if (/^[a-zA-Z]$/.test(event.key)) {
    handleKey(event.key.toUpperCase());
  }
});

async function start() {
  try {
    await connectActivity();
    await loadGame();
  } catch (error) {
    setNotice(error.message, true);
  }
}

render();
void start();
