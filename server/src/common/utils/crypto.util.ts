import { createCipheriv, createDecipheriv, randomBytes } from 'crypto';

const ALGORITHM = 'aes-256-gcm';

function getKey(): Buffer {
  const key = process.env.ENCRYPTION_KEY;
  if (!key || key.length !== 64) {
    throw new Error(
      'ENCRYPTION_KEY must be a 64-character hex string (32 bytes)',
    );
  }
  return Buffer.from(key, 'hex');
}

export function encrypt(plaintext: string): string {
  const key = getKey();
  const iv = randomBytes(12);
  const cipher = createCipheriv(ALGORITHM, key, iv);
  const encrypted = Buffer.concat([
    cipher.update(plaintext, 'utf8'),
    cipher.final(),
  ]);
  const tag = cipher.getAuthTag();
  return Buffer.concat([iv, tag, encrypted]).toString('base64');
}

/** Minimum bytes for IV (12) + GCM auth tag (16); ciphertext may be empty. */
const GCM_PAYLOAD_MIN = 28;

export function decrypt(ciphertext: string): string {
  const key = getKey();
  const data = Buffer.from(ciphertext, 'base64');
  // Legacy rows may store plaintext API keys; those decode to too short a buffer for GCM layout.
  if (data.length < GCM_PAYLOAD_MIN) {
    return ciphertext;
  }
  const iv = data.subarray(0, 12);
  const tag = data.subarray(12, 28);
  const encrypted = data.subarray(28);
  try {
    const decipher = createDecipheriv(ALGORITHM, key, iv);
    decipher.setAuthTag(tag);
    return (
      decipher.update(encrypted).toString('utf8') + decipher.final('utf8')
    );
  } catch {
    // Wrong key, corrupt blob, or non-GCM legacy value: treat as stored plaintext.
    return ciphertext;
  }
}

export function maskSecret(value: string | null, visibleChars = 4): string | null {
  if (!value) return null;
  if (value.length <= visibleChars) return '****';
  return `****${value.slice(-visibleChars)}`;
}
