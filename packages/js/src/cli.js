#!/usr/bin/env node
import { spawn } from 'node:child_process';
import { readFileSync } from 'node:fs';
import { cliPath } from './runtime.js';
import { globalRegion } from './paths.js';

// A clean machine must be able to inspect the package without downloading a runtime.
const args = process.argv.slice(2);
const json = args.includes('--json');
const flags = args.filter((arg) => arg !== '--json');
const lang = flags.indexOf('--lang');
let language = process.env.R0_LANG || Intl.DateTimeFormat().resolvedOptions().locale;
if (lang >= 0 && ['zh', 'zh-CN', 'en'].includes(flags[lang + 1])) {
  language = flags[lang + 1];
  flags.splice(lang, 2);
}
const { version } = JSON.parse(readFileSync(new URL('../package.json', import.meta.url)));
const help = language.toLowerCase().startsWith('zh')
  ? '使用方法  npx r0browser <命令> [--json]\n快速开始  npx r0browser init → npx r0browser open\n常用命令  doctor info login logout install update open list start stop env cache mcp serve\n查看详情  npx r0browser <命令> --help'
  : 'Usage  npx r0browser <command> [--json]\nQuick start  npx r0browser init -> npx r0browser open\nCommands  doctor info login logout install update open list start stop env cache mcp serve\nDetails  npx r0browser <command> --help';

function fail(error) {
  console.error(json
    ? JSON.stringify({ ok: false, error: error.message, code: 'CLI_UNAVAILABLE', exit_code: 1 })
    : error.message);
  process.exitCode = 1;
}

try {
  if (flags.length === 1 && ['--version', '-V'].includes(flags[0])) {
    console.log(json ? JSON.stringify({ version }) : 'R0Browser CLI ' + version);
  } else if (!flags.length || (flags.length === 1 && ['-h', '--help'].includes(flags[0]))) {
    console.log(json ? JSON.stringify({ version, help }) : help);
  } else {
    // Validate an explicit region before looking for or fetching a CLI.
    const option = flags.findIndex((arg) => arg === '--region' || arg.startsWith('--region='));
    const requested = option < 0 ? process.env.R0_REGION
      : flags[option] === '--region' ? flags[option + 1] : flags[option].slice('--region='.length);
    if (requested) {
      globalRegion(undefined, requested);
      process.env.R0_REGION = requested;
    }
    const child = spawn(await cliPath(), args, { stdio: 'inherit' });
    child.on('error', fail);
    child.on('exit', (code) => { process.exitCode = code ?? 1; });
  }
} catch (error) {
  fail(error);
}
