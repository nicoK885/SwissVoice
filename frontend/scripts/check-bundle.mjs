// Fails the build if anything resembling a secret ends up in the client bundle.
// Checks generic key patterns and, if configured, the actual OPENAI_API_KEY value.
import { readdirSync, readFileSync, statSync, existsSync } from 'node:fs';
import { join, resolve, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';

const root = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const dist = join(root, 'dist');
if (!existsSync(dist)) {
  console.error('check-bundle: dist/ not found. Run the build first.');
  process.exit(1);
}

const secrets = [];
const envKey = process.env.OPENAI_API_KEY?.trim();
if (envKey) secrets.push(envKey);
const dotenv = join(root, '..', '.env');
if (existsSync(dotenv)) {
  for (const line of readFileSync(dotenv, 'utf8').split(/\r?\n/)) {
    const match = line.match(/^\s*(OPENAI_API_KEY|SWISSVOICE_OPENAI_API_KEY|SWISSVOICE_ACCESS_TOKEN)\s*=\s*"?([^"#\s]+)"?/);
    if (match && match[2]) secrets.push(match[2]);
  }
}

const patterns = [/sk-[A-Za-z0-9_-]{16,}/, /OPENAI_API_KEY/, /SWISSVOICE_ACCESS_TOKEN/];
const problems = [];

function walk(dir) {
  for (const name of readdirSync(dir)) {
    const path = join(dir, name);
    if (statSync(path).isDirectory()) {
      walk(path);
      continue;
    }
    if (/\.(png|ico|woff2?)$/.test(name)) continue;
    const text = readFileSync(path, 'utf8');
    for (const pattern of patterns) {
      if (pattern.test(text)) problems.push(`${path}: matches ${pattern}`);
    }
    for (const secret of secrets) {
      if (secret.length >= 8 && text.includes(secret)) problems.push(`${path}: contains a configured secret value`);
    }
  }
}

walk(dist);
if (problems.length > 0) {
  console.error('check-bundle: possible secrets in the client bundle:\n' + problems.join('\n'));
  process.exit(1);
}
console.log(`check-bundle: OK (no secrets found in dist/; ${secrets.length} configured secret value(s) checked)`);
