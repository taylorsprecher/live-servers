'use strict';
/**
 * Connected-phone registry.
 *
 * Phones register from the frontend phone page (frontend/phone.html)
 * so an operator can see which phones are connected to the Cell Tower
 * LAN service: a phone connects once, then heartbeats while its page
 * is open. A phone counts as ONLINE when it was seen within the last
 * ONLINE_WINDOW_MS (90 s); the page heartbeats every 30 s, so two
 * missed beats read as offline.
 *
 * Persistence mirrors keys.js: a single JSON file in DATA_DIR
 * (phones.json) with atomic tmp+rename writes. Records hold only a
 * label, timestamps, and the connecting browser's user agent — no
 * credentials or key material of any kind.
 *
 * Like the service's other read/admin APIs there is no authentication
 * here (local demo posture, see README) — do not expose this service
 * beyond localhost as-is.
 */
const crypto = require('node:crypto');
const fs = require('node:fs');
const path = require('node:path');

const ONLINE_WINDOW_MS = 90_000;
const MAX_LABEL_LEN = 80;
const MAX_UA_LEN = 300;

class PhoneRegistry {
  /** @param {string} dataDir  directory holding phones.json */
  constructor(dataDir) {
    this.file = path.join(dataDir, 'phones.json');
    this.data = { version: 1, phones: [] };
    if (fs.existsSync(this.file)) {
      this.data = JSON.parse(fs.readFileSync(this.file, 'utf8'));
    }
    this._save();
  }

  _save() {
    const tmp = this.file + '.tmp';
    fs.writeFileSync(tmp, JSON.stringify(this.data, null, 2));
    fs.renameSync(tmp, this.file);
  }

  _public(rec, now = Date.now()) {
    return {
      id: rec.id,
      label: rec.label,
      connected_at: rec.connected_at,
      last_seen: rec.last_seen,
      user_agent: rec.user_agent,
      online: now - Date.parse(rec.last_seen) <= ONLINE_WINDOW_MS,
    };
  }

  /** Register a phone. Label is optional and defaults to "Phone". */
  connect({ label, userAgent } = {}) {
    const now = new Date().toISOString();
    const clean = typeof label === 'string' ? label.trim().slice(0, MAX_LABEL_LEN) : '';
    const rec = {
      id: `phone-${crypto.randomBytes(4).toString('hex')}`,
      label: clean || 'Phone',
      connected_at: now,
      last_seen: now,
      user_agent: typeof userAgent === 'string' ? userAgent.slice(0, MAX_UA_LEN) : null,
    };
    this.data.phones.push(rec);
    this._save();
    return this._public(rec);
  }

  /** Refresh a phone's last-seen time. Returns null for unknown ids. */
  heartbeat(id) {
    const rec = this.data.phones.find((p) => p.id === id);
    if (!rec) return null;
    rec.last_seen = new Date().toISOString();
    this._save();
    return this._public(rec);
  }

  /** Every registered phone, oldest first, with its online flag. */
  list() {
    const now = Date.now();
    return this.data.phones.map((rec) => this._public(rec, now));
  }

  count() {
    return this.data.phones.length;
  }

  onlineCount() {
    const now = Date.now();
    return this.data.phones.filter(
      (rec) => now - Date.parse(rec.last_seen) <= ONLINE_WINDOW_MS
    ).length;
  }
}

module.exports = { PhoneRegistry, ONLINE_WINDOW_MS };
