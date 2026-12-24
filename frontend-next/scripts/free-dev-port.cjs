// npm runs this before "next dev --port 3000". Never match clients of the port.
const { execFileSync } = require('node:child_process');
const net = require('node:net');
const { setTimeout: delay } = require('node:timers/promises');

const port = 3000;
const options = { encoding: 'utf8', windowsHide: true, maxBuffer: 8 * 1024 * 1024 };

function isFree() {
  return new Promise((resolve, reject) => {
    const server = net.createServer();
    server.once('error', error => error.code === 'EADDRINUSE' ? resolve(false) : reject(error));
    server.listen({ port, exclusive: true }, () => server.close(() => resolve(true)));
  });
}

function tcpRows() {
  return execFileSync('netstat.exe', ['-ano'], options).split(/\r?\n/)
    .map(row => row.trim().split(/\s+/)).filter(fields => fields[0] === 'TCP' && fields.length === 5);
}

// Some Windows sessions omit the LISTENING row. Match only the server end
// of our own loopback connection, never an arbitrary established client.
async function loopbackOwner(host) {
  const socket = net.connect(port, host);
  try {
    const connected = await new Promise(resolve => {
      socket.once('connect', () => resolve(true));
      socket.once('error', () => resolve(false));
      socket.setTimeout(1200, () => resolve(false));
    });
    if (!connected) return;
    const address = host === '::1' ? '[::1]' : host;
    const server = address + ':' + port;
    const client = address + ':' + socket.localPort;
    const row = tcpRows().find(([, local, remote]) => local === server && remote === client);
    if (row) return Number(row[4]);
  } finally {
    socket.destroy();
  }
}

async function listeners() {
  if (process.platform !== 'win32') {
    return execFileSync('lsof', ['-nP', '-t', '-iTCP:' + port, '-sTCP:LISTEN'], options)
      .trim().split(/\s+/).map(Number);
  }
  const owners = new Set();
  for (const [, local, remote, state, pid] of tcpRows()) {
    if (local.endsWith(':' + port) && remote.endsWith(':0') && state === 'LISTENING') {
      owners.add(Number(pid));
    }
  }
  if (!owners.size) {
    for (const host of ['127.0.0.1', '::1']) {
      const owner = await loopbackOwner(host);
      if (owner) owners.add(owner);
    }
  }
  return [...owners];
}

async function releasePort() {
  if (await isFree()) return;
  const owners = await listeners();
  for (const pid of owners) {
    if (!Number.isSafeInteger(pid) || pid <= 4 || pid === process.pid || pid === process.ppid) {
      throw new Error('Cannot stop protected process ' + pid);
    }
    console.log('Stopping PID ' + pid + ' on TCP port ' + port);
    try {
      process.kill(pid, 'SIGTERM');
    } catch (error) {
      if (error.code !== 'ESRCH') throw error;
    }
  }
  for (let attempt = 0; attempt < 40; attempt++) {
    if (await isFree()) return;
    await delay(125);
  }
  throw new Error('Port 3000 is still occupied. Check listener permissions or a restarting service.');
}

releasePort().catch(error => {
  console.error('Cannot start Chrona on port 3000.', error.message);
  process.exitCode = 1;
});
