/*
  CodeArena student pages: dashboard, test page, solve page.
  (Loaded after codearena.js, only on these pages.)

  1. Countdown timers (display only: the server enforces every deadline).
  2. Exam integrity: report tab switches, blocked paste attempts and leaving
     fullscreen; the warning bars and the optional fullscreen mode.
  3. Solve page: code editor (static/js/editor.js: CodeMirror, or the plain
     textarea if it could not load; Tab key, paste blocked), language switch,
     autosave, Run / Submit, the results panel, and the one final submit
     when the time runs out.

  Program output and test data are put into the page with textContent only,
  never innerHTML. Every POST sends the CSRF token in the X-CSRFToken header.
  localStorage can throw (private mode, blocked storage): every access is
  wrapped in try/catch.
*/
(function () {
  "use strict";

  /* ---- Small helpers ------------------------------------------------- */

  function readStorage(key) {
    try {
      return window.localStorage.getItem(key);
    } catch (error) {
      return null;
    }
  }

  function writeStorage(key, value) {
    try {
      window.localStorage.setItem(key, value);
    } catch (error) {
      /* Storage full or blocked: the server copy is all there is. */
    }
  }

  function csrfToken(scope) {
    var input = (scope || document).querySelector('input[name="csrfmiddlewaretoken"]');
    return input ? input.value : "";
  }

  var NETWORK_ERROR = "Could not reach the server. Check your connection, or reload the page (you may need to log in again).";

  // Every endpoint answers JSON. Anything else (a login page after the session
  // ended, a CSRF error page) is turned into an error result.
  function readJson(response) {
    var type = response.headers.get("Content-Type") || "";
    if (type.indexOf("application/json") === -1) {
      return { ok: false, status: response.status, data: { error: NETWORK_ERROR } };
    }
    return response.json().then(function (data) {
      return { ok: response.ok, status: response.status, data: data || {} };
    });
  }

  function post(url, fields, token, keepalive) {
    var body = new URLSearchParams();
    Object.keys(fields).forEach(function (key) { body.append(key, fields[key]); });
    var init = {
      method: "POST",
      credentials: "same-origin",
      headers: { "X-CSRFToken": token, "Accept": "application/json" },
      body: body
    };
    // keepalive lets a request finish after the page is closed; browsers limit its body to 64 KB.
    if (keepalive && body.toString().length < 60000) init.keepalive = true;
    return fetch(url, init).then(readJson);
  }

  function el(tag, className, text) {
    var node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }

  function emit(name, detail) {
    var event;
    try {
      event = new CustomEvent(name, { detail: detail });
    } catch (error) {
      event = document.createEvent("CustomEvent");
      event.initCustomEvent(name, false, false, detail);
    }
    document.dispatchEvent(event);
  }

  /* ---- 1. Countdowns -------------------------------------------------- */

  function pad(number) { return number < 10 ? "0" + number : String(number); }

  function formatSeconds(total) {
    var hours = Math.floor(total / 3600);
    var minutes = Math.floor((total % 3600) / 60);
    var seconds = total % 60;
    return (hours > 0 ? hours + ":" + pad(minutes) : pad(minutes)) + ":" + pad(seconds);
  }

  function initCountdown(node) {
    var until = Number(node.getAttribute("data-until")) * 1000;
    // The server's clock at render time: corrects a wrong clock on this computer.
    var offset = Number(node.getAttribute("data-server-now")) * 1000 - Date.now();
    var text = node.querySelector("[data-ca-countdown-text]");
    var icon = node.querySelector("[data-ca-countdown-icon]");
    var note = node.querySelector("[data-ca-countdown-note]");
    var endedText = node.getAttribute("data-ended-text") || "Time is up";
    var reload = node.hasAttribute("data-ca-reload-on-end");
    var warned = false;
    var ended = false;
    var timer = null;

    function setIcon(name) {
      if (icon && !icon.classList.contains(name)) icon.className = "bi " + name;
    }

    function setNote(value) {
      if (note && note.textContent !== value) note.textContent = value;
    }

    function tick() {
      var remaining = Math.max(0, Math.ceil((until - (Date.now() + offset)) / 1000));
      if (remaining > 0) {
        text.textContent = formatSeconds(remaining);
        // Low time is shown by shape and words too, not only by the amber colour.
        var low = remaining <= 300;
        node.classList.toggle("is-warning", low);
        setIcon(low ? "bi-hourglass-bottom" : "bi-stopwatch");
        setNote(low ? " left. Less than 5 minutes remaining." : " left.");
        if (remaining <= 10 && !warned) {
          warned = true;
          emit("ca:countdown-soon", { node: node });
        }
        return;
      }
      if (ended) return;
      ended = true;
      window.clearInterval(timer);
      text.textContent = endedText;
      setIcon("bi-hourglass-bottom");
      setNote("");
      node.classList.remove("is-warning");
      node.classList.add("is-ended");
      emit("ca:countdown-end", { node: node });
      if (reload) window.setTimeout(function () { window.location.reload(); }, 2000);
    }

    tick();
    timer = window.setInterval(tick, 1000);
  }

  var countdowns = document.querySelectorAll("[data-ca-countdown]");
  for (var c = 0; c < countdowns.length; c++) initCountdown(countdowns[c]);

  /* ---- 2. Exam integrity ---------------------------------------------- */

  // Our own confirm() dialogs take focus away from the window; they must not
  // count as leaving the test. suppressUntil pauses the reporting briefly.
  var suppressUntil = 0;

  function safeConfirm(message) {
    suppressUntil = Date.now() + 10 * 60 * 1000;
    var answer = window.confirm(message);
    suppressUntil = Date.now() + 1000;
    return answer;
  }

  // Forms with data-ca-confirm (e.g. "Finish test") ask first.
  document.addEventListener("submit", function (event) {
    var form = event.target;
    var message = form && form.getAttribute && form.getAttribute("data-ca-confirm");
    if (message && !safeConfirm(message)) event.preventDefault();
  });

  function initIntegrity(root) {
    var url = root.getAttribute("data-url");
    var token = csrfToken(root);
    var count = Number(root.getAttribute("data-count")) || 0;
    var bar = root.querySelector("[data-ca-switch-bar]");
    var countText = root.querySelector("[data-ca-switch-count]");
    var closeButton = root.querySelector("[data-ca-switch-close]");
    var active = true;
    var leavingPage = false;
    var away = false;
    var lastReport = 0;
    var lastPasteReport = 0;

    function showCount() { countText.textContent = String(count); }

    function report(kind) {
      if (!active || leavingPage) return;
      var now = Date.now();
      if (now < suppressUntil) return;
      if (now - lastReport < 1000) return; // At most once per second (blur + hidden is one switch).
      lastReport = now;
      away = true;
      count += 1; // Shown at once; corrected by the server's answer.
      post(url, { kind: kind }, token, true).then(function (result) {
        if (result.ok && typeof result.data.count === "number") {
          count = result.data.count;
          showCount();
        } else if (result.status === 409) {
          active = false; // The attempt is over.
        }
      }).catch(function () { /* Offline: the count shown stays the local one. */ });
    }

    // Paste attempts and fullscreen exits: stored for the teacher, not counted as tab switches.
    function recordEvent(kind) {
      if (!active) return;
      post(url, { kind: kind }, token, true).then(function (result) {
        if (result.status === 409) active = false;
      }).catch(function () { /* Offline: not recorded. */ });
    }

    function cameBack() {
      if (!away || !active) return;
      away = false;
      showCount();
      bar.hidden = false;
    }

    document.addEventListener("visibilitychange", function () {
      if (document.visibilityState === "hidden") report("hidden");
      else cameBack();
    });
    window.addEventListener("blur", function () { report("blur"); });
    window.addEventListener("focus", cameBack);

    // Going to another page of the test (or reloading) hides this page too.
    // beforeunload / pagehide fire before that, so it is not counted.
    window.addEventListener("beforeunload", function () {
      leavingPage = true;
      // If the page did not unload after all (cancelled navigation), report again.
      window.setTimeout(function () { leavingPage = false; }, 5000);
    });
    window.addEventListener("pagehide", function () { leavingPage = true; });
    window.addEventListener("pageshow", function () { leavingPage = false; });

    closeButton.addEventListener("click", function () { bar.hidden = true; });
    document.addEventListener("ca:countdown-end", function () { active = false; });

    // Blocked paste / drop in the editor (solve page): at most one event per 2 seconds.
    document.addEventListener("ca:paste-blocked", function () {
      var now = Date.now();
      if (now - lastPasteReport < 2000) return;
      lastPasteReport = now;
      recordEvent("paste_attempt");
    });

    initFullscreen(root, recordEvent, function () { return active && !leavingPage; });
  }

  /* Optional fullscreen. requestFullscreen() only ever runs on a click. Leaving
     fullscreen during the attempt is recorded and a bar offers to go back.
     Going to another page of the test always leaves fullscreen (browsers do
     that): the next page shows the bar again without recording anything.
     A browser without fullscreen (or one that refuses it) just works normally. */
  function initFullscreen(root, recordEvent, canRecord) {
    var startButtons = document.querySelectorAll("[data-ca-fs-start]");
    var fsBar = root.querySelector("[data-ca-fs-bar]");
    var fsText = root.querySelector("[data-ca-fs-text]");
    var returnButton = root.querySelector("[data-ca-fs-return]");
    var fsClose = root.querySelector("[data-ca-fs-close]");
    var docEl = document.documentElement;
    var request = docEl.requestFullscreen || docEl.webkitRequestFullscreen;
    var enabled = !!request && (document.fullscreenEnabled || document.webkitFullscreenEnabled);
    var wantKey = "codearena-fullscreen:" + (root.getAttribute("data-attempt") || "");
    var wasFullscreen = false;

    function isFullscreen() { return !!(document.fullscreenElement || document.webkitFullscreenElement); }

    function wantsFullscreen() {
      try { return window.sessionStorage.getItem(wantKey) === "1"; } catch (error) { return false; }
    }

    function setWants(value) {
      try {
        if (value) window.sessionStorage.setItem(wantKey, "1");
        else window.sessionStorage.removeItem(wantKey);
      } catch (error) { /* Storage blocked: the bar just does not come back on the next page. */ }
    }

    function showBar(text) {
      if (!fsBar) return;
      if (text && fsText) fsText.textContent = text;
      fsBar.hidden = false;
    }

    function updateButtons() {
      for (var i = 0; i < startButtons.length; i++) startButtons[i].hidden = !enabled || isFullscreen();
    }

    function enter() {
      var result;
      try {
        result = request.call(docEl);
      } catch (error) {
        result = null;
      }
      setWants(true);
      if (result && typeof result.then === "function") {
        result.then(function () {
          if (fsBar) fsBar.hidden = true;
        }).catch(function () {
          setWants(false); // Refused: carry on without fullscreen.
          updateButtons();
        });
      }
    }

    if (!enabled) return; // Not supported: the buttons stay hidden.
    updateButtons();
    for (var b = 0; b < startButtons.length; b++) startButtons[b].addEventListener("click", enter);
    if (returnButton) returnButton.addEventListener("click", enter);
    if (fsClose) fsClose.addEventListener("click", function () { fsBar.hidden = true; });

    function onChange() {
      var now = isFullscreen();
      if (now) {
        wasFullscreen = true;
        if (fsBar) fsBar.hidden = true;
      } else if (wasFullscreen) {
        wasFullscreen = false;
        if (canRecord()) {
          recordEvent("fullscreen_exit");
          showBar("You left fullscreen. This is recorded.");
        }
      }
      updateButtons();
    }
    document.addEventListener("fullscreenchange", onChange);
    document.addEventListener("webkitfullscreenchange", onChange);
    document.addEventListener("ca:countdown-end", function () {
      setWants(false);
      if (fsBar) fsBar.hidden = true;
    });

    // Came from another page of the test in fullscreen: offer to go back (nothing is recorded).
    if (wantsFullscreen() && !isFullscreen()) showBar("Fullscreen ends when you open another page. Go back to fullscreen?");
  }

  var integrity = document.querySelector("[data-ca-integrity]");
  if (integrity) initIntegrity(integrity);

  /* ---- 3. Solve page -------------------------------------------------- */

  var SHORT_LIMIT = 200;
  var FULL_LIMIT = 10000;

  /* Verdicts in words for students. The solve page sends the table from
     judge/student_words.py (json_script "ca-verdict-words", with this problem's
     limits in the hints), so the words match the pages. The copy below is only
     a fallback if that data is missing. */
  var WORDS = {
    AC: { css: "ca-v-ac", words: "Accepted", hint: "" },
    WA: { css: "ca-v-wa", words: "Wrong answer", hint: "Your output was different from the expected output." },
    RE: { css: "ca-v-re", words: "Error while running", hint: "Your program stopped with an error while it was running." },
    CE: { css: "ca-v-ce", words: "Compilation error", hint: "Your code could not be compiled. The compiler output shows the line with the mistake." },
    TLE: { css: "ca-v-limit", words: "Too slow (time limit)", hint: "Your program took longer than the time limit." },
    MLE: { css: "ca-v-limit", words: "Too much memory", hint: "Your program used more than the memory limit." },
    OLE: { css: "ca-v-limit", words: "Too much output", hint: "Your program printed more output than is allowed." },
    IE: { css: "ca-v-ie", words: "System error (not your fault)", hint: "Something went wrong on our side. Please submit again: it does not count toward your limit." }
  };
  (function loadWords() {
    var node = document.getElementById("ca-verdict-words");
    if (!node) return;
    try {
      var data = JSON.parse(node.textContent);
      Object.keys(data || {}).forEach(function (code) {
        if (data[code] && data[code].words) WORDS[code] = data[code];
      });
    } catch (error) {
      /* Keep the fallback words. */
    }
  })();

  // Same look as templates/judge/includes/student_verdict.html: the words, then the short code small.
  function verdictBadge(verdict, status) {
    if (!verdict && status === "internal_error") verdict = "IE";
    var info = verdict ? WORDS[verdict] : null;
    if (info) {
      var wrap = el("span", "ca-sv");
      wrap.appendChild(el("span", "ca-verdict ca-sv-word " + info.css, info.words));
      var code = el("span", "ca-sv-code", verdict);
      code.setAttribute("aria-hidden", "true");
      wrap.appendChild(code);
      return wrap;
    }
    if (verdict) return el("span", "ca-verdict ca-v-other", verdict);
    if (status === "queued" || status === "running") {
      var pending = el("span", "ca-verdict ca-sv-word ca-v-pending");
      var spinner = el("span", "spinner-border");
      spinner.setAttribute("aria-hidden", "true");
      pending.appendChild(spinner);
      pending.appendChild(document.createTextNode(status === "queued" ? "Waiting for the judge" : "Being judged"));
      return pending;
    }
    return el("span", "text-muted", "–");
  }

  function verdictHint(verdict) {
    var info = verdict ? WORDS[verdict] : null;
    return info && info.hint ? info.hint : "";
  }

  function truncate(text, limit) {
    return text.length > limit ? text.slice(0, limit - 1) + "…" : text;
  }

  // Same structure as templates/judge/includes/clip.html.
  function clip(text, fullLength, isError) {
    var box = el("div", "ca-clip");
    text = text || "";
    if (!text) {
      box.appendChild(el("pre", "ca-out is-empty", "(empty)"));
      return box;
    }
    var length = fullLength || text.length;
    var extra = isError ? " is-error" : "";
    box.appendChild(el("pre", "ca-out ca-clip-short" + extra, truncate(text, SHORT_LIMIT)));
    if (length > SHORT_LIMIT) {
      var details = el("details");
      var summary = el("summary");
      summary.appendChild(el("span", "ca-when-closed", "Show all (" + length + " characters)"));
      summary.appendChild(el("span", "ca-when-open", "Show less"));
      details.appendChild(summary);
      details.appendChild(el("pre", "ca-out" + extra, truncate(text, FULL_LIMIT)));
      if (length > FULL_LIMIT) details.appendChild(el("div", "ca-clip-note", "Cut at 10,000 characters."));
      box.appendChild(details);
    }
    return box;
  }

  /* Test result strip: one square per test case, coloured by verdict. Same look as
     templates/judge/includes/test_strip.html (judge/strip.py). Each square carries only
     the test number, hidden or public, and the verdict; hidden ones get a lock. */
  var STRIP_TONES = { AC: "ac", WA: "fail", RE: "fail", CE: "ce", TLE: "limit", MLE: "limit", OLE: "limit", IE: "ie" };
  // Same icons as judge/strip.py ICONS.
  var STRIP_ICONS = { TLE: "clock", MLE: "cpu", OLE: "text-paragraph" };

  // Same as judge/formatting.py format_memory: KB below 1024, MB with one decimal above; 0 = not measured.
  function formatMemory(kb) {
    kb = Number(kb) || 0;
    if (kb <= 0) return "–";
    if (kb < 1024) return Math.round(kb) + " KB";
    return (kb / 1024).toFixed(1) + " MB";
  }
  var STRIP_MAX = 60;

  function stripCell(number, hidden, verdict, missing) {
    var name = WORDS[verdict] ? WORDS[verdict].words : verdict;
    var label = verdict
      ? "Test " + number + ", " + (hidden ? "hidden" : "public") + ", " + name
      : "Test " + number + ", " + missing;
    var cell = el("span", "ca-strip-cell ca-s-" + (verdict ? (STRIP_TONES[verdict] || "other") : "none"));
    cell.setAttribute("role", "listitem");
    cell.title = label;
    cell.appendChild(el("span", "visually-hidden", label));
    var iconName = verdict ? STRIP_ICONS[verdict] : "";
    if (iconName) {
      var icon = el("i", "bi bi-" + iconName);
      icon.setAttribute("aria-hidden", "true");
      cell.appendChild(icon);
    }
    if (hidden) {
      var lock = el("i", iconName ? "bi bi-lock-fill ca-strip-lock" : "bi bi-lock-fill");
      lock.setAttribute("aria-hidden", "true");
      cell.appendChild(lock);
    }
    return cell;
  }

  function resultStrip(data) {
    var wrap = el("div", "ca-strip-wrap");
    var strip = el("span", "ca-strip");
    strip.setAttribute("role", "list");
    strip.setAttribute("aria-label", "Result per test case");
    var cells = [];
    (data.results || []).forEach(function (row) {
      if (!row.custom) cells.push([cells.length + 1, row.hidden, row.verdict || ""]);
    });
    while (cells.length < data.total) cells.push([cells.length + 1, false, ""]);
    cells.slice(0, STRIP_MAX).forEach(function (cell) {
      strip.appendChild(stripCell(cell[0], cell[1], cell[2], data.done ? "not run" : "waiting"));
    });
    if (cells.length > STRIP_MAX) strip.appendChild(el("span", "ca-strip-more", "+" + (cells.length - STRIP_MAX)));
    if (cells.length) wrap.appendChild(strip);
    wrap.appendChild(el("span", "ca-strip-count", data.passed + " of " + data.total));
    return wrap;
  }

  function meta(label, value) {
    var item = el("span", "", label + " ");
    if (typeof value === "string") item.appendChild(el("strong", "", value));
    else item.appendChild(value);
    return item;
  }

  function labelled(label, node) {
    var box = el("div", "col-sm-6");
    box.appendChild(el("div", "ca-example-label", label));
    box.appendChild(node);
    return box;
  }

  function renderResults(body, data) {
    body.textContent = "";

    var head = el("div", "ca-result-head");
    var title = el("div", "fw-semibold", (data.kind === "run" ? "Run #" : "Submission #") + data.id);
    title.appendChild(el("span", "text-muted fw-normal small ms-2", data.language_display));
    if (data.auto_submitted) {
      var autoTag = el("span", "ca-badge ca-badge-info ca-badge-sm ms-2", "auto-submitted");
      autoTag.title = "Submitted automatically when the time ran out";
      title.appendChild(autoTag);
    }
    head.appendChild(title);
    var visibility = data.visibility || "full";
    // "submitted" (the test's "During the test" setting): the server sent no verdict,
    // no counts and no test details, only the message. A system error is still shown.
    if (visibility === "submitted" && !data.internal_error) {
      if (data.done) {
        var sent = el("span", "ca-pstatus is-submitted");
        var sentIcon = el("i", "bi bi-send-check");
        sentIcon.setAttribute("aria-hidden", "true");
        sent.appendChild(sentIcon);
        sent.appendChild(document.createTextNode("Submitted"));
        head.appendChild(sent);
      } else {
        head.appendChild(verdictBadge("", data.status));
      }
      body.appendChild(head);
      body.appendChild(el("p", "ca-result-pad mb-0", data.message));
      return;
    }
    head.appendChild(verdictBadge(data.verdict, data.status));
    body.appendChild(head);

    // One plain sentence under a failed result.
    var hint = data.done && !data.internal_error && data.verdict !== "AC" ? verdictHint(data.verdict) : "";
    if (hint) body.appendChild(el("p", "ca-sv-hint ca-result-pad mb-0", hint));

    if (visibility === "full" && (data.kind !== "run" || data.total)) {
      var stripRow = el("div", "ca-result-pad");
      stripRow.appendChild(resultStrip(data));
      body.appendChild(stripRow);
    } else if (visibility === "verdict" && data.done && !data.internal_error) {
      body.appendChild(el("p", "ca-result-pad mb-0 fw-semibold", "Passed " + data.passed + " of " + data.total + " tests."));
      body.appendChild(el("p", "ca-result-pad small text-muted mb-0", "During this test you see the verdict and how many tests passed. The result of every test is shown when your teacher releases the results."));
    }

    var line = el("div", "ca-result-meta");
    var statusNode = el("strong", "d-inline-flex align-items-center gap-2");
    if (!data.done) {
      var spinner = el("span", "spinner-border spinner-border-sm text-primary");
      spinner.setAttribute("aria-hidden", "true");
      statusNode.appendChild(spinner);
    }
    statusNode.appendChild(document.createTextNode(data.internal_error ? "System error" : data.status_display));
    line.appendChild(meta("Status", statusNode));
    if (data.max_time_ms !== null && data.max_time_ms !== undefined) {
      line.appendChild(meta("Longest time", data.max_time_ms + " ms (limit " + data.time_limit_ms + ")"));
    }
    if (data.memory_limit_mb !== undefined && data.max_memory_kb !== null && data.max_memory_kb !== undefined) {
      line.appendChild(meta("Most memory", formatMemory(data.max_memory_kb) + " (limit " + data.memory_limit_mb + " MB)"));
    }
    body.appendChild(line);

    if (data.internal_error) {
      var alertBox = el("div", "ca-result-pad");
      var alert = el("div", "alert alert-secondary mb-0");
      alert.setAttribute("role", "alert");
      var icon = el("i", "ca-alert-icon bi bi-hdd-network");
      icon.setAttribute("aria-hidden", "true");
      alert.appendChild(icon);
      alert.appendChild(el("div", "ca-alert-text", data.message));
      alertBox.appendChild(alert);
      body.appendChild(alertBox);
    }

    if (data.compile_output) {
      var compile = el("div", "ca-result-pad");
      compile.appendChild(el("div", "ca-example-label", "Compiler output"));
      compile.appendChild(el("pre", "ca-code ca-code-sm", data.compile_output));
      body.appendChild(compile);
    }

    if (data.results && data.results.length) {
      var list = el("ul", "ca-list ca-test-list");
      data.results.forEach(function (row) {
        var item = el("li");
        var rowHead = el("div", "ca-test-head");
        var name = el("span", "fw-semibold", row.custom ? "Custom input" : "Test " + row.number);
        rowHead.appendChild(name);
        if (!row.custom) {
          rowHead.appendChild(row.hidden ? el("span", "ca-badge ca-badge-ink", "Hidden") : el("span", "ca-badge ca-badge-info", "Public"));
        }
        if (row.custom && !row.verdict) rowHead.appendChild(el("span", "small text-muted", "Ran"));
        else rowHead.appendChild(verdictBadge(row.verdict, ""));
        var usage = row.time_ms + " ms";
        // Memory only for public and custom rows (the server sends none for hidden ones).
        if (!row.hidden && row.memory_kb !== undefined) usage += " · " + formatMemory(row.memory_kb);
        rowHead.appendChild(el("span", "ca-num small text-muted ms-auto", usage));
        item.appendChild(rowHead);

        // Hidden test cases: only number, verdict and time (the server sends nothing else).
        if (!row.hidden) {
          var grid = el("div", "row g-2 mt-1");
          grid.appendChild(labelled("Input", clip(row.input, row.input_length, false)));
          if (!row.custom) grid.appendChild(labelled("Expected output", clip(row.expected, row.expected_length, false)));
          grid.appendChild(labelled("Your output", clip(row.output, row.output_length, false)));
          if (row.stderr) grid.appendChild(labelled("Errors (stderr)", clip(row.stderr, row.stderr_length, true)));
          item.appendChild(grid);
        }
        list.appendChild(item);
      });
      body.appendChild(list);
      if (data.done && data.total > data.results.filter(function (r) { return !r.custom; }).length) {
        body.appendChild(el("p", "small text-muted ca-result-pad mb-0 pt-2", "Some test cases were not run because this problem stops at the first failed test case."));
      }
    } else if (data.done && !data.internal_error && !data.compile_output) {
      body.appendChild(el("p", "small text-muted ca-result-pad mb-0", "No test results."));
    }
  }

  function initSolve(root) {
    var data = JSON.parse(document.getElementById("ca-editor-data").textContent);
    var editorNode = root.querySelector("[data-ca-editor]");
    var select = root.querySelector("[data-ca-language]");
    var status = root.querySelector("[data-ca-save-status]");
    var customInput = root.querySelector("[data-ca-custom-input]");
    var runButton = root.querySelector("[data-ca-run]");
    var submitButton = root.querySelector("[data-ca-submit]");
    var usedText = root.querySelector("[data-ca-used]");
    var errorBox = root.querySelector("[data-ca-action-error]");
    var errorText = root.querySelector("[data-ca-action-error-text]");
    var rateNote = root.querySelector("[data-ca-rate-note]");
    var rateNoteText = root.querySelector("[data-ca-rate-note-text]");
    var pasteNote = root.querySelector("[data-ca-paste-note]");
    var resultsBody = root.querySelector("[data-ca-results-body]");
    var resultsLink = root.querySelector("[data-ca-results-link]");
    var resultsTab = root.querySelector("[data-ca-dock-results-tab]");
    var timeUpBox = document.querySelector("[data-ca-time-up]");
    var token = csrfToken(root);
    var submitUrl = root.getAttribute("data-submit-url");
    var draftUrl = root.getAttribute("data-draft-url");
    var finalUrl = root.getAttribute("data-final-url");
    var timeUpNote = document.querySelector("[data-ca-time-up-note]");
    var storagePrefix = root.getAttribute("data-storage-key");
    var maxSubmissions = root.getAttribute("data-max");
    var canWork = root.getAttribute("data-can-work") === "1";

    var languages = {};
    data.languages.forEach(function (language) { languages[language.code] = language; });
    var current = languages[select.value] ? select.value : data.initial;

    // CodeMirror if it loaded, else the plain textarea (static/js/editor.js).
    // The textarea stays in the page and is kept in sync: codeNow() reads it.
    var editor = window.CodeArenaEditor.create(editorNode, {
      language: current,
      readOnly: !canWork,
      blockPaste: true,
      label: "Code",
      onBlocked: function () { showPasteNote(); }
    });

    function codeNow() {
      editor.save();
      return editorNode.value;
    }

    /* -- Code for a language: server draft, else starter; a newer unsaved browser copy wins. -- */

    function localKey(language) { return storagePrefix + ":" + language; }

    function readLocal(language) {
      try {
        var copy = JSON.parse(readStorage(localKey(language)) || "null");
        return copy && typeof copy.code === "string" ? copy : null;
      } catch (error) {
        return null;
      }
    }

    function writeLocal(language, code, saved) {
      writeStorage(localKey(language), JSON.stringify({ code: code, t: Date.now(), saved: saved }));
    }

    function serverCode(language) {
      var info = languages[language];
      if (!info) return "";
      return info.draft !== null && info.draft !== undefined ? info.draft : info.starter;
    }

    function codeFor(language) {
      var code = serverCode(language);
      var local = readLocal(language);
      var info = languages[language];
      // Only a copy the server never received, and newer than the server's draft.
      if (canWork && local && !local.saved && local.code !== code &&
          (!info || !info.draft_saved_ms || local.t > info.draft_saved_ms)) {
        return { code: local.code, restored: true };
      }
      return { code: code, restored: false };
    }

    /* -- Autosave: 3 s after typing stops, when the page is hidden, before switching language. -- */

    var savedCode = {}; // language -> the code the server has
    var unsaved = {}; // language -> code the server has not confirmed yet
    var saveTimer = null;
    var saving = false;
    var saveAgain = false;
    var retryDelay = 5000;
    var urgent = false; // The last 10 seconds: every change is saved at once (no debounce).
    var inflight = null; // The save request on its way, if any.

    function wait(normal) { return urgent ? 0 : normal; }

    function isDirty() {
      return Object.keys(unsaved).length > 0 || editor.getValue() !== savedCode[current];
    }

    function setStatus(text, kind) {
      status.textContent = text;
      status.className = "ca-save-status" + (kind ? " is-" + kind : "");
    }

    function scheduleSave(delay) {
      window.clearTimeout(saveTimer);
      saveTimer = window.setTimeout(function () { save(false); }, delay);
    }

    // Sends one language's unsaved code; schedules itself again if more is waiting.
    function save(keepalive) {
      window.clearTimeout(saveTimer);
      if (!canWork) return;
      var text = codeNow();
      if (text !== savedCode[current]) unsaved[current] = text;
      var language = Object.keys(unsaved)[0];
      if (!language) {
        setStatus("Saved", "ok");
        return;
      }
      if (saving) {
        saveAgain = true;
        return;
      }
      var code = unsaved[language];
      saving = true;
      setStatus("Saving...", "pending");
      inflight = post(draftUrl, { language: language, code: code }, token, keepalive).then(function (result) {
        saving = false;
        if (result.ok) {
          savedCode[language] = code;
          if (unsaved[language] === code) delete unsaved[language];
          languages[language].draft = code;
          languages[language].draft_saved_ms = result.data.saved_ms;
          writeLocal(language, code, true);
          retryDelay = 5000;
          status.title = "";
          if (isDirty()) scheduleSave(wait(saveAgain ? 500 : 1000));
          else setStatus("Saved", "ok");
        } else if (result.data && result.data.time_up) {
          timeUp();
        } else {
          retry(result.data && result.data.error);
        }
        saveAgain = false;
      }).catch(function () {
        saving = false;
        saveAgain = false;
        retry(NETWORK_ERROR);
      });
    }

    function retry(reason) {
      setStatus("Not saved, retrying", "error");
      status.title = reason || "";
      scheduleSave(retryDelay);
      retryDelay = Math.min(retryDelay * 2, 30000);
    }

    function loadLanguage(language) {
      current = language;
      var start = codeFor(language);
      editor.setLanguage(language);
      editor.setValue(start.code);
      if (start.restored) {
        unsaved[language] = start.code;
        setStatus("Restored unsaved code from this browser. Saving...", "pending");
        scheduleSave(500);
      } else {
        savedCode[language] = start.code;
        if (canWork && !isDirty()) setStatus("Saved", "ok");
      }
    }

    loadLanguage(current);
    select.value = current;

    editor.onChange(function () {
      if (!canWork) return;
      var text = codeNow();
      unsaved[current] = text;
      writeLocal(current, text, false); // Backup in case the server cannot be reached.
      setStatus("Saving...", "pending");
      scheduleSave(wait(3000));
    });

    document.addEventListener("visibilitychange", function () {
      if (document.visibilityState === "hidden" && isDirty()) save(true);
    });
    window.addEventListener("pagehide", function () { if (isDirty()) save(true); });
    document.addEventListener("ca:countdown-soon", function () {
      urgent = true;
      if (isDirty()) save(false);
    });

    /* -- Language switch -- */

    function normalise(text) {
      return (text || "").replace(/\r\n/g, "\n").replace(/[ \t]+$/gm, "").replace(/\s+$/, "");
    }

    select.addEventListener("change", function () {
      var next = select.value;
      if (next === current || !languages[next]) return;
      var text = codeNow();
      var untouched = normalise(text) === "" || normalise(text) === normalise(languages[current].starter);
      if (!untouched) {
        var ok = safeConfirm(
          "Switch to " + languages[next].name + "? The editor will show your " + languages[next].name +
          " code (or its starter code). Your " + languages[current].name +
          " code is saved and comes back when you switch back."
        );
        if (!ok) {
          select.value = current;
          return;
        }
      }
      if (canWork && text !== savedCode[current]) {
        unsaved[current] = text;
        languages[current].draft = text; // So switching back shows it even before the save finishes.
        save(false);
      }
      loadLanguage(next);
      editor.focus();
    });

    /* -- Paste and drop are blocked during the test (static/js/editor.js does the blocking). --
       This is a DETERRENT, NOT SECURITY: a student can still type code in,
       use the browser's developer tools, or another device. It only makes
       copying code in from elsewhere inconvenient and reminds students that
       a test is individual work. The server does not rely on it. Each blocked
       attempt is also reported to the teacher (at most one per 2 seconds). */

    var pasteTimer = null;

    function showPasteNote() {
      pasteNote.hidden = false;
      window.clearTimeout(pasteTimer);
      pasteTimer = window.setTimeout(function () { pasteNote.hidden = true; }, 3000);
      emit("ca:paste-blocked", {});
    }

    /* -- Run / Submit and the results panel -- */

    var pollTimer = null;
    var busy = false;

    function setBusy(value) {
      busy = value;
      runButton.disabled = value || !canWork;
      submitButton.disabled = value || !canWork;
    }

    // Run, Submit and errors bring the Results tab of the dock to the front.
    function showResultsTab() {
      if (resultsTab && window.bootstrap && window.bootstrap.Tab) {
        window.bootstrap.Tab.getOrCreateInstance(resultsTab).show();
      }
    }

    function showError(message) {
      errorText.textContent = message || "Something went wrong.";
      errorBox.hidden = false;
      showResultsTab();
    }

    function hideError() { errorBox.hidden = true; }

    // "Too many runs. Try again in N seconds." next to the buttons (the server
    // refused it with 429 and created nothing). Hidden again when the wait is over.
    var rateTimer = null;

    function showRateNote(message, seconds) {
      if (!rateNote) {
        showError(message);
        return;
      }
      rateNoteText.textContent = message;
      rateNote.hidden = false;
      window.clearTimeout(rateTimer);
      rateTimer = window.setTimeout(function () { rateNote.hidden = true; }, Math.max(1, Number(seconds) || 5) * 1000);
    }

    function track(url) {
      window.clearTimeout(pollTimer);
      poll(url, 0);
    }

    function poll(url, failures) {
      fetch(url, { credentials: "same-origin", cache: "no-store", headers: { "Accept": "application/json" } })
        .then(readJson)
        .then(function (result) {
          if (!result.ok) throw new Error(result.data.error);
          renderResults(resultsBody, result.data);
          resultsLink.href = result.data.page_url;
          resultsLink.hidden = false;
          if (result.data.done) {
            setBusy(false);
          } else {
            setBusy(true);
            pollTimer = window.setTimeout(function () { poll(url, 0); }, 2000);
          }
        })
        .catch(function () {
          // Keep trying, a little slower; the judge result is not lost.
          pollTimer = window.setTimeout(function () { poll(url, failures + 1); }, failures > 3 ? 8000 : 4000);
        });
    }

    function send(kind) {
      if (!canWork || busy) return;
      if (kind === "submit" && !safeConfirm(
        "Submit this code? It is judged on all test cases and uses 1 of your " + maxSubmissions + " submissions."
      )) return;
      hideError();
      setBusy(true);
      if (isDirty()) save(false);
      post(submitUrl, {
        language: current,
        code: codeNow(),
        custom_input: kind === "run" ? customInput.value : "",
        kind: kind
      }, token, false).then(function (result) {
        if (result.ok) {
          if (kind === "submit") usedText.textContent = String(result.data.used);
          showResultsTab();
          track(result.data.status_url);
          return;
        }
        setBusy(false);
        if (result.status === 429 && result.data.rate_limited) {
          showRateNote(result.data.error, result.data.retry_after);
          return;
        }
        showError(result.data.error);
        if (result.data.time_up) timeUp();
      }).catch(function () {
        setBusy(false);
        showError(NETWORK_ERROR);
      });
    }

    runButton.addEventListener("click", function () { send("run"); });
    submitButton.addEventListener("click", function () { send("submit"); });

    /* -- Time is up: lock everything (the server refuses anyway). -- */

    function timeUp() {
      if (!canWork) return;
      canWork = false;
      window.clearTimeout(saveTimer);
      editor.setReadOnly(true);
      customInput.readOnly = true;
      select.disabled = true;
      runButton.disabled = true;
      submitButton.disabled = true;
      if (timeUpBox) timeUpBox.hidden = false;
      var lost = isDirty();
      setStatus(lost ? "Time is up: the last changes were not saved" : "Saved", lost ? "error" : "ok");
    }

    /* -- 0:00: save once more, then ask for ONE final submit of the open problem.
       The request carries NO code: the server submits the latest draft it
       saved BEFORE the end (a save that arrives after the end is refused, so
       code typed after the end is never used). The server's own auto-submit a
       few seconds later is the real guarantee (also when this page is closed). -- */

    // The last save at 0:00, whatever canWork says. Resolves when every request has an answer.
    function saveAtEnd() {
      var text = codeNow();
      if (text !== savedCode[current]) unsaved[current] = text;
      var requests = [inflight || Promise.resolve()];
      Object.keys(unsaved).forEach(function (language) {
        var code = unsaved[language];
        requests.push(post(draftUrl, { language: language, code: code }, token, true).then(function (result) {
          if (result.ok) {
            savedCode[language] = code;
            if (unsaved[language] === code) delete unsaved[language];
          }
        }));
      });
      return Promise.all(requests.map(function (request) {
        return request.catch(function () { /* Not saved: the earlier draft counts. */ });
      }));
    }

    var finalSent = false;

    function showTimeUpNote(message) {
      if (timeUpNote) timeUpNote.textContent = message;
      if (timeUpBox) timeUpBox.hidden = false;
    }

    function finalSubmit(saved) {
      if (finalSent || !finalUrl) return;
      finalSent = true;
      saved.then(function () {
        setStatus(isDirty() ? "Time is up: the last changes were not saved" : "Saved", isDirty() ? "error" : "ok");
        return post(finalUrl, {}, token, true).then(function (result) {
          if (result.ok) {
            showTimeUpNote(result.data.message || "Time is up. Your last saved code was submitted.");
            if (result.data.submitted) {
              if (typeof result.data.used === "number") usedText.textContent = String(result.data.used);
              showResultsTab();
              track(result.data.status_url);
            }
          } else {
            showTimeUpNote(result.data.error || "Time is up.");
          }
        });
      }).catch(function () {
        showTimeUpNote("Time is up. The server could not be reached; your last saved code is submitted automatically.");
      });
    }

    document.addEventListener("ca:countdown-end", function () {
      var wasWorking = canWork;
      var saved = wasWorking ? saveAtEnd() : null; // Before timeUp() locks the editor and stops autosave.
      timeUp();
      if (wasWorking) finalSubmit(saved);
    });

    var latestUrl = root.getAttribute("data-latest-url");
    if (latestUrl) track(latestUrl);
    if (!canWork) setStatus("Read only", "");
  }

  var solveRoot = document.querySelector("[data-ca-solve]");
  if (solveRoot) initSolve(solveRoot);
})();
