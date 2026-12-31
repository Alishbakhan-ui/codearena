/*
  CodeArena code editor (task 5C-2): the student solve page and the teacher's
  Try code page. Loaded after the CodeMirror 5 scripts (cdnjs) and before
  student.js.

  window.CodeArenaEditor.create(textarea, options) returns one small object
  with the same methods whichever way the editor works:

    getValue() setValue(text) save() focus() setReadOnly(bool)
    setLanguage("python" | "c" | "cpp") onChange(fn) refresh()

  - With CodeMirror (syntax colours, line numbers, bracket matching, a dark
    theme in light and dark mode, JetBrains Mono, tab size 4, Tab indents
    with 4 spaces, Shift+Tab outdents, Esc then Tab leaves the editor).
  - Without it (CDN down, old browser, any error while starting it): the
    plain textarea, with the same Tab keys, so the page still works.

  The textarea always stays in the form and is kept in sync (save() is called
  on every change and before every submit / fetch), so the server side does
  not change. onChange fires only for the user's own edits, never for
  setValue().

  options.blockPaste: paste and drop are blocked (CodeMirror "paste"/"drop"
  events and beforeChange with origin "paste"; on the textarea the paste,
  drop and beforeinput events) and options.onBlocked() is called. This is a
  DETERRENT, NOT SECURITY: see student.js.

  Forms with data-ca-try-editor (Try code) get an editor automatically; the
  form's language select switches the syntax colours.
*/
(function () {
  "use strict";

  var INDENT = "    "; // Tab inserts 4 spaces.
  var MODES = { python: "python", c: "text/x-csrc", cpp: "text/x-c++src" };
  var editors = [];

  function codeMirrorReady() {
    var CM = window.CodeMirror;
    return typeof CM === "function" && typeof CM.fromTextArea === "function" &&
      CM.modes && CM.modes.python && CM.modes.clike;
  }

  /* ---- CodeMirror --------------------------------------------------------- */

  function createCodeMirror(textarea, options) {
    var CM = window.CodeMirror;
    var listeners = [];
    var escapePressed = false;
    var readOnly = !!options.readOnly;

    function blocked() {
      if (typeof options.onBlocked === "function") options.onBlocked();
    }

    var cm = CM.fromTextArea(textarea, {
      mode: MODES[options.language] || null,
      theme: "codearena",
      lineNumbers: true,
      matchBrackets: true,
      indentUnit: 4,
      tabSize: 4,
      indentWithTabs: false,
      smartIndent: true,
      lineWrapping: false,
      readOnly: readOnly,
      dragDrop: !options.blockPaste, // Dropping text is a paste too.
      spellcheck: false,
      autocorrect: false,
      autocapitalize: false,
      screenReaderLabel: options.label || "Code",
      extraKeys: {
        Tab: function (instance) {
          if (escapePressed || readOnly) {
            escapePressed = false;
            return CM.Pass; // Normal Tab: move to the next control.
          }
          if (instance.somethingSelected()) instance.execCommand("indentMore");
          else instance.replaceSelection(INDENT, "end", "+input");
        },
        "Shift-Tab": function (instance) {
          if (escapePressed || readOnly) {
            escapePressed = false;
            return CM.Pass;
          }
          instance.execCommand("indentLess");
        }
      }
    });
    cm.getWrapperElement().classList.add("ca-cm");
    cm.getWrapperElement().classList.toggle("is-readonly", readOnly);

    // Esc, then Tab, leaves the editor (keyboard users are never trapped).
    cm.on("keydown", function (instance, event) {
      if (event.key === "Escape") escapePressed = true;
      else if (event.key !== "Tab" && event.key !== "Shift") escapePressed = false;
    });

    if (options.blockPaste) {
      cm.on("paste", function (instance, event) {
        event.preventDefault();
        blocked();
      });
      cm.on("drop", function (instance, event) {
        event.preventDefault();
        blocked();
      });
      // Anything that still arrives as a paste (context menu, drag and drop) is cancelled.
      cm.on("beforeChange", function (instance, change) {
        if (change.origin === "paste" || change.origin === "drop") {
          change.cancel();
          blocked();
        }
      });
    }

    cm.on("change", function (instance, change) {
      cm.save(); // Keep the textarea in sync.
      if (change.origin === "setValue") return;
      for (var i = 0; i < listeners.length; i++) listeners[i]();
    });

    return {
      kind: "codemirror",
      getValue: function () { return cm.getValue(); },
      setValue: function (text) {
        cm.setValue(text || "");
        cm.clearHistory(); // Undo must not bring back another language's code.
        cm.save();
      },
      save: function () { cm.save(); },
      focus: function () { cm.focus(); },
      setReadOnly: function (value) {
        readOnly = !!value;
        cm.setOption("readOnly", readOnly);
        cm.getWrapperElement().classList.toggle("is-readonly", readOnly);
      },
      setLanguage: function (language) { cm.setOption("mode", MODES[language] || null); },
      onChange: function (fn) { listeners.push(fn); },
      refresh: function () { cm.refresh(); }
    };
  }

  /* ---- Plain textarea (fallback) -------------------------------------------- */

  function createPlain(textarea, options) {
    var escapePressed = false;

    function blocked(event) {
      event.preventDefault();
      if (typeof options.onBlocked === "function") options.onBlocked();
    }

    function replaceRange(from, to, text) {
      textarea.focus();
      textarea.setSelectionRange(from, to);
      var done = false;
      try {
        // Keeps the browser's undo history working.
        done = text !== "" && document.execCommand && document.execCommand("insertText", false, text);
      } catch (error) {
        done = false;
      }
      if (!done) {
        textarea.setRangeText(text, from, to, "end");
        textarea.dispatchEvent(new Event("input", { bubbles: true }));
      }
    }

    function indent(outdent) {
      var value = textarea.value;
      var start = textarea.selectionStart;
      var end = textarea.selectionEnd;
      if (!outdent && start === end) {
        replaceRange(start, end, INDENT);
        return;
      }
      var lineStart = value.lastIndexOf("\n", start - 1) + 1;
      var blockEnd = end > start && value.charAt(end - 1) === "\n" ? end - 1 : end;
      var lineEnd = value.indexOf("\n", blockEnd);
      if (lineEnd === -1) lineEnd = value.length;
      var lines = value.slice(lineStart, lineEnd).split("\n");
      var firstRemoved = 0;
      var changed = lines.map(function (line, index) {
        if (!outdent) return INDENT + line;
        var match = line.match(/^( {1,4}|\t)/);
        if (index === 0 && match) firstRemoved = match[0].length;
        return match ? line.slice(match[0].length) : line;
      });
      var replacement = changed.join("\n");
      if (replacement === value.slice(lineStart, lineEnd)) return;
      replaceRange(lineStart, lineEnd, replacement);
      if (start === end) {
        var caret = Math.max(lineStart, start - firstRemoved);
        textarea.setSelectionRange(caret, caret);
      } else {
        textarea.setSelectionRange(lineStart, lineStart + replacement.length);
      }
    }

    textarea.addEventListener("keydown", function (event) {
      if (event.key === "Escape") {
        escapePressed = true;
        return;
      }
      if (event.key !== "Tab" || event.ctrlKey || event.altKey || event.metaKey) {
        escapePressed = false;
        return;
      }
      if (escapePressed || textarea.readOnly) {
        escapePressed = false;
        return; // Normal Tab: move to the next control.
      }
      event.preventDefault();
      indent(event.shiftKey);
    });

    if (options.blockPaste) {
      textarea.addEventListener("paste", blocked);
      textarea.addEventListener("drop", blocked);
      textarea.addEventListener("beforeinput", function (event) {
        if (event.inputType && /^insertFrom(Paste|Drop|PasteAsQuotation)/.test(event.inputType)) blocked(event);
      });
    }
    if (options.readOnly) textarea.readOnly = true;

    return {
      kind: "textarea",
      getValue: function () { return textarea.value; },
      setValue: function (text) { textarea.value = text || ""; },
      save: function () { /* The textarea is the editor. */ },
      focus: function () { textarea.focus(); },
      setReadOnly: function (value) { textarea.readOnly = !!value; },
      setLanguage: function () { /* No syntax colours without CodeMirror. */ },
      onChange: function (fn) { textarea.addEventListener("input", function () { fn(); }); },
      refresh: function () { /* Nothing to measure. */ }
    };
  }

  /* ---- Public API ------------------------------------------------------------- */

  function create(textarea, options) {
    options = options || {};
    var editor = null;
    if (codeMirrorReady()) {
      try {
        editor = createCodeMirror(textarea, options);
      } catch (error) {
        // CodeMirror failed half-way: remove what it added and use the textarea.
        var next = textarea.nextSibling;
        if (next && next.classList && next.classList.contains("CodeMirror")) next.parentNode.removeChild(next);
        textarea.style.display = "";
        editor = null;
      }
    }
    if (!editor) editor = createPlain(textarea, options);
    editors.push(editor);
    return editor;
  }

  window.CodeArenaEditor = { create: create, modes: MODES };

  // An editor that was created in a hidden tab measures itself when the tab opens.
  document.addEventListener("shown.bs.tab", function () {
    for (var i = 0; i < editors.length; i++) editors[i].refresh();
  });

  /* ---- Try code (teacher problem page) ----------------------------------------- */

  var tryForms = document.querySelectorAll("form[data-ca-try-editor]");
  for (var f = 0; f < tryForms.length; f++) {
    (function (form) {
      var textarea = form.querySelector('textarea[name="code"]');
      var select = form.querySelector('select[name="language"]');
      if (!textarea) return;
      var editor = create(textarea, { language: select ? select.value : "", label: "Code" });
      if (select) select.addEventListener("change", function () { editor.setLanguage(select.value); });
      form.addEventListener("submit", function () { editor.save(); });
    })(tryForms[f]);
  }
})();
