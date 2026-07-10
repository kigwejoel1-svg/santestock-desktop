const { app, BrowserWindow, Menu, dialog } = require('electron');
const { spawn, execFile } = require('child_process');
const path = require('path');
const fs = require('fs');
const http = require('http');

let backendProcess = null;
let splashWindow = null;
let mainWindow = null;

const PORT_START = 8756;

// PyInstaller ne nomme l'exécutable avec ".exe" que sur Windows ; sur macOS/Linux
// c'est un binaire Unix sans extension portant le même nom que --name.
const BACKEND_BIN = process.platform === 'win32' ? 'run_desktop_server.exe' : 'run_desktop_server';

// L'icône de fenêtre (BrowserWindow) accepte un .ico sur Windows ; sur macOS/Linux
// un .png fait l'affaire (l'icône du Dock/app bundle, elle, vient du .icns configuré
// dans package.json > build.mac.icon, indépendamment de ceci).
const WINDOW_ICON = path.join(
  __dirname, 'build', 'icons',
  process.platform === 'win32' ? 'icon.ico' : '512x512.png'
);

function backendExePath() {
  if (app.isPackaged) {
    return path.join(process.resourcesPath, 'backend', BACKEND_BIN);
  }
  // Mode dev (npm start) : pointe directement sur le build PyInstaller le plus récent,
  // sans passer par extraResources (qui n'existe qu'une fois l'app empaquetée).
  return path.join(__dirname, '..', 'backend', 'dist', 'run_desktop_server', BACKEND_BIN);
}

function createSplashWindow() {
  splashWindow = new BrowserWindow({
    width: 320,
    height: 320,
    frame: false,
    resizable: false,
    alwaysOnTop: true,
    transparent: false,
    icon: WINDOW_ICON,
    webPreferences: { devTools: false },
  });
  splashWindow.loadFile('splash.html');
  splashWindow.center();
}

function createMainWindow(port) {
  mainWindow = new BrowserWindow({
    width: 1280,
    height: 800,
    show: false,
    icon: WINDOW_ICON,
    webPreferences: {
      devTools: !app.isPackaged,
      contextIsolation: true,
      nodeIntegration: false,
      preload: path.join(__dirname, 'preload.js'),
    },
  });

  mainWindow.once('ready-to-show', () => {
    if (splashWindow) {
      splashWindow.close();
      splashWindow = null;
    }
    mainWindow.show();
  });

  mainWindow.loadURL(`http://127.0.0.1:${port}/`);
}

function startBackend() {
  const dataDir = app.getPath('userData');
  const exePath = backendExePath();

  if (!fs.existsSync(exePath)) {
    dialog.showErrorBox(
      'SantéStock — Erreur de démarrage',
      `Le composant serveur est introuvable :\n${exePath}\n\nRéinstallez l'application.`
    );
    app.quit();
    return;
  }

  backendProcess = spawn(exePath, [], {
    windowsHide: true,
    stdio: 'ignore',
    env: {
      ...process.env,
      SANTESTOCK_DATA_DIR: dataDir,
      SANTESTOCK_PORT: String(PORT_START),
    },
  });

  backendProcess.on('error', (err) => {
    dialog.showErrorBox('SantéStock — Erreur de démarrage', `Impossible de démarrer le serveur :\n${err.message}`);
    app.quit();
  });

  waitForPortFile(dataDir, (port) => {
    waitForHttp(port, () => createMainWindow(port), () => {
      dialog.showErrorBox(
        'SantéStock — Erreur de démarrage',
        "Le serveur local n'a pas répondu à temps. Relancez l'application ; si le problème persiste, contactez le support."
      );
      app.quit();
    });
  });
}

function waitForPortFile(dataDir, onReady, attemptsLeft = 100) {
  const portFile = path.join(dataDir, 'port.txt');
  if (fs.existsSync(portFile)) {
    const port = parseInt(fs.readFileSync(portFile, 'utf-8').trim(), 10);
    if (!Number.isNaN(port)) {
      onReady(port);
      return;
    }
  }
  if (attemptsLeft <= 0) {
    dialog.showErrorBox('SantéStock — Erreur de démarrage', "Le serveur local n'a pas démarré à temps.");
    app.quit();
    return;
  }
  setTimeout(() => waitForPortFile(dataDir, onReady, attemptsLeft - 1), 200);
}

function waitForHttp(port, onReady, onTimeout, attemptsLeft = 100) {
  const req = http.get({ host: '127.0.0.1', port, path: '/', timeout: 1000 }, (res) => {
    res.destroy();
    onReady();
  });
  req.on('error', () => {
    if (attemptsLeft <= 0) {
      onTimeout();
      return;
    }
    setTimeout(() => waitForHttp(port, onReady, onTimeout, attemptsLeft - 1), 200);
  });
  req.on('timeout', () => req.destroy());
}

function killBackend() {
  if (backendProcess && backendProcess.pid) {
    if (process.platform === 'win32') {
      // ChildProcess.kill() ne tue que le process immédiat, pas son arbre :
      // taskkill /T garantit qu'aucun run_desktop_server.exe ne survit à la
      // fermeture d'Electron.
      try {
        execFile('taskkill', ['/PID', String(backendProcess.pid), '/T', '/F']);
      } catch (e) {
        // Rien à faire : le process est probablement déjà arrêté.
      }
    } else {
      // waitress ne crée pas de sous-processus sur macOS/Linux : un signal direct
      // suffit à l'arrêter proprement.
      try {
        backendProcess.kill('SIGTERM');
      } catch (e) {
        // Rien à faire : le process est probablement déjà arrêté.
      }
    }
    backendProcess = null;
  }
}

app.whenReady().then(() => {
  if (app.isPackaged) {
    Menu.setApplicationMenu(null);
  }
  createSplashWindow();
  startBackend();
});

app.on('before-quit', killBackend);
app.on('window-all-closed', () => {
  killBackend();
  app.quit();
});
