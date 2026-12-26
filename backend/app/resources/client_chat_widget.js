/* NexusCore website chat helper.
 * Load on a client site with:
 *   <script src="https://YOUR-BACKEND/addons/widget.js?key=CLIENT_KEY" async></script>
 * The widget answers only from the saved site info and booking slots. A
 * booking is shown as saved only after the server returns a saved row.
 */
(function () {
  var script = document.currentScript;
  if (!script) return;
  var src = script.getAttribute('src') || '';
  var base = src.replace(/\/addons\/widget\.js(\?.*)?$/, '');
  var key = script.getAttribute('data-key') || '';
  if (!key) {
    try {
      key = new URL(src, window.location.href).searchParams.get('key') || '';
    } catch (error) {
      key = '';
    }
  }
  if (!base || !key) return;

  var css =
    '.nxw-root{position:fixed;right:18px;bottom:18px;z-index:2147483000;font-family:system-ui,-apple-system,Segoe UI,sans-serif;color:#10201d}' +
    '.nxw-bubble{width:54px;height:54px;border-radius:50%;border:0;background:#5ff0d3;color:#06231f;font-size:22px;font-weight:700;cursor:pointer;box-shadow:0 10px 30px rgba(0,0,0,.22)}' +
    '.nxw-panel{width:320px;max-width:calc(100vw - 32px);height:440px;max-height:calc(100vh - 100px);background:#fff;border-radius:18px;border:1px solid #d7e5e1;box-shadow:0 18px 50px rgba(0,0,0,.25);display:flex;flex-direction:column;overflow:hidden;position:absolute;right:0;bottom:66px}' +
    '.nxw-head{padding:12px 14px;background:#0d2b26;color:#eafffb;font-weight:600;display:flex;justify-content:space-between;align-items:center;font-size:14px}' +
    '.nxw-close{background:none;border:0;color:#9fe8da;font-size:18px;cursor:pointer;line-height:1}' +
    '.nxw-log{flex:1;overflow-y:auto;padding:12px;display:flex;flex-direction:column;gap:8px;background:#f6fbfa}' +
    '.nxw-msg{max-width:85%;padding:8px 10px;border-radius:12px;font-size:13px;line-height:1.4;white-space:pre-wrap}' +
    '.nxw-bot{background:#e7f8f4;color:#0d2b26;align-self:flex-start}' +
    '.nxw-user{background:#0d2b26;color:#fff;align-self:flex-end}' +
    '.nxw-form{display:flex;gap:6px;padding:10px;border-top:1px solid #d7e5e1;background:#fff}' +
    '.nxw-form input{flex:1;min-width:0;border:1px solid #c9dad6;border-radius:10px;padding:8px 10px;font-size:13px}' +
    '.nxw-form button{border:0;border-radius:10px;background:#0d9488;color:#fff;padding:8px 12px;font-size:13px;cursor:pointer}' +
    '.nxw-book{display:flex;flex-direction:column;gap:6px;padding:10px;border-top:1px solid #d7e5e1;background:#fff}' +
    '.nxw-book input,.nxw-book select,.nxw-book textarea{border:1px solid #c9dad6;border-radius:10px;padding:7px 9px;font-size:13px}' +
    '.nxw-book button{border:0;border-radius:10px;background:#5ff0d3;color:#06231f;font-weight:600;padding:8px 12px;font-size:13px;cursor:pointer}' +
    '.nxw-note{font-size:11px;color:#4a635e;margin:0}';
  var style = document.createElement('style');
  style.textContent = css;
  document.head.appendChild(style);

  var root = document.createElement('div');
  root.className = 'nxw-root';
  var bubble = document.createElement('button');
  bubble.type = 'button';
  bubble.className = 'nxw-bubble';
  bubble.setAttribute('aria-label', 'Chat with us');
  bubble.textContent = '…';
  var panel = document.createElement('div');
  panel.className = 'nxw-panel';
  panel.style.display = 'none';
  panel.innerHTML =
    '<div class="nxw-head"><span class="nxw-title">Chat with us</span>' +
    '<button type="button" class="nxw-close" aria-label="Close chat">&times;</button></div>' +
    '<div class="nxw-log" aria-live="polite"></div>' +
    '<div class="nxw-book" style="display:none"></div>' +
    '<form class="nxw-form"><input class="nxw-input" aria-label="Type your message" placeholder="Type your message" autocomplete="off" />' +
    '<button type="submit">Send</button></form>';
  root.appendChild(panel);
  root.appendChild(bubble);
  document.body.appendChild(root);

  var log = panel.querySelector('.nxw-log');
  var form = panel.querySelector('.nxw-form');
  var input = panel.querySelector('.nxw-input');
  var bookBox = panel.querySelector('.nxw-book');
  var title = panel.querySelector('.nxw-title');
  var history = [];
  var config = { business_name: 'us', greeting: '' };
  var slots = [];

  function add(text, who) {
    var div = document.createElement('div');
    div.className = 'nxw-msg ' + (who === 'user' ? 'nxw-user' : 'nxw-bot');
    div.textContent = text;
    log.appendChild(div);
    log.scrollTop = log.scrollHeight;
  }

  function showBooking() {
    if (!slots.length) {
      add('No booking times are open right now. Please call us and we will find a time.', 'bot');
      return;
    }
    bookBox.style.display = 'flex';
    bookBox.innerHTML =
      '<p class="nxw-note">Your appointment is saved only after you press Save appointment.</p>' +
      '<input class="nxw-name" aria-label="Your name" placeholder="Your name" />' +
      '<input class="nxw-phone" aria-label="Your phone" placeholder="Phone (optional)" />' +
      '<select class="nxw-slot" aria-label="Choose a time"></select>' +
      '<textarea class="nxw-notes" rows="2" aria-label="Notes" placeholder="Anything we should know? (optional)"></textarea>' +
      '<button type="button" class="nxw-save">Save appointment</button>';
    var select = bookBox.querySelector('.nxw-slot');
    slots.forEach(function (slot) {
      var option = document.createElement('option');
      option.value = slot;
      option.textContent = slot;
      select.appendChild(option);
    });
    bookBox.querySelector('.nxw-save').addEventListener('click', function () {
      var name = bookBox.querySelector('.nxw-name').value.trim();
      var phone = bookBox.querySelector('.nxw-phone').value.trim();
      var slot = select.value;
      var notes = bookBox.querySelector('.nxw-notes').value.trim();
      if (!name) {
        add('Please add your name first.', 'bot');
        return;
      }
      fetch(base + '/addons/widget/' + encodeURIComponent(key) + '/bookings', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ name: name, phone: phone, slot: slot, notes: notes }),
      })
        .then(function (res) {
          return res.json().then(function (body) {
            return { ok: res.ok, body: body };
          });
        })
        .then(function (result) {
          if (!result.ok) {
            add(result.body.detail || 'The appointment was not saved. Please try again.', 'bot');
            return;
          }
          bookBox.style.display = 'none';
          slots = result.body.available_slots || slots.filter(function (item) { return item !== slot; });
          add('Your appointment is saved for ' + result.body.booking.slot + '. The team will see it.', 'bot');
        })
        .catch(function () {
          add('The appointment was not saved because the server could not be reached.', 'bot');
        });
    });
  }

  function send(message) {
    var text = message.trim();
    if (!text) return;
    add(text, 'user');
    history.push({ role: 'user', content: text });
    input.value = '';
    fetch(base + '/addons/widget/' + encodeURIComponent(key) + '/chat', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ message: text, history: history.slice(-10) }),
    })
      .then(function (res) { return res.json().then(function (body) { return { ok: res.ok, body: body }; }); })
      .then(function (result) {
        if (!result.ok) {
          add(result.body.detail || 'The chat helper is not available right now.', 'bot');
          return;
        }
        add(result.body.reply || 'I will ask a person to follow up.', 'bot');
        history.push({ role: 'assistant', content: result.body.reply || '' });
        if (Array.isArray(result.body.slots)) {
          slots = result.body.slots;
        }
        if (result.body.booking) {
          showBooking();
        }
      })
      .catch(function () {
        add('The chat helper could not be reached. Please call us instead.', 'bot');
      });
  }

  form.addEventListener('submit', function (event) {
    event.preventDefault();
    send(input.value);
  });
  bubble.addEventListener('click', function () {
    panel.style.display = 'flex';
    bubble.style.display = 'none';
    if (!log.childNodes.length) {
      add(config.greeting || ('Hi! Ask us a question or book an appointment with ' + config.business_name + '.'), 'bot');
    }
    input.focus();
  });
  panel.querySelector('.nxw-close').addEventListener('click', function () {
    panel.style.display = 'none';
    bubble.style.display = 'block';
  });

  fetch(base + '/addons/widget/' + encodeURIComponent(key) + '/config')
    .then(function (res) {
      if (!res.ok) throw new Error('offline');
      return res.json();
    })
    .then(function (body) {
      config = body;
      title.textContent = 'Chat with ' + (body.business_name || 'us');
      bubble.textContent = '?';
      bubble.setAttribute('aria-label', 'Chat with ' + (body.business_name || 'us'));
    })
    .catch(function () {
      bubble.textContent = '?';
    });
})();
