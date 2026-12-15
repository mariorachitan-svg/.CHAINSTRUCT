const vscode = require("vscode");
const fs = require("fs");
const path = require("path");
const cp = require("child_process");

function readColors(extensionDirectory) {
  const localColors = path.join(extensionDirectory, "COLORS.CLRS");
  const colorsPath = fs.existsSync(localColors)
    ? localColors
    : path.join(extensionDirectory, "..", "COLORS.CLRS");
  const result = {};
  try {
    const text = fs.readFileSync(colorsPath, "utf8");
    for (const line of text.split(/\r?\n/)) {
      const match = line.match(/^([^=]+?)\s*=\s*(.+)$/);
      if (!match) continue;
      let key = match[1].trim().toUpperCase();
      let value = match[2].trim();
      if (/^rgb\s*\(/i.test(value)) {
        value = value.replace(/^rgb\s*\(/i, "").replace(/\)$/, "");
        const parts = value.split(",").map(part => parseInt(part.trim(), 10));
        if (parts.length === 3) {
          value = "#" + parts.map(part => part.toString(16).padStart(2, "0")).join("");
        }
      } else if (/^red$/i.test(value)) {
        value = "#F44747";
      }
      result[key] = value;
    }
  } catch (error) {
    return result;
  }
  return result;
}

function applyColors(extensionDirectory) {
  const colors = readColors(extensionDirectory);
  const scopeRules = [
    ["comment.line.double-dash.chainstruct", colors.COMMENT],
    ["keyword.control.chainstruct", colors.KEYWORD],
    ["entity.name.namespace.chainstruct", colors.CHCT || colors.CHAINSTRUCT],
    ["entity.name.function.chainstruct", colors.COMMAND || colors.CHAINSTRUCT],
    ["string.quoted.double.chainstruct", colors.STRING],
    ["constant.numeric.chainstruct", colors.NUMBER],
    ["constant.language.chainstruct", colors.CONSTANT],
    ["support.class.plugin.chainstruct", colors.PLUGIN],
    ["variable.parameter.chainstruct", colors["VARIABLE/ARGUMENT"]],
    ["variable.other.chainstruct", colors["VARIABLE/ARGUMENT"]],
  ];
  const rules = scopeRules
    .filter(([, color]) => /^#[0-9A-F]{6}$/i.test(color || ""))
    .map(([scope, foreground]) => ({ scope, settings: { foreground } }));
  if (rules.length === 0) return;

  const config = vscode.workspace.getConfiguration();
  const current = config.inspect("editor.tokenColorCustomizations");
  const existing = current && current.workspaceValue
    ? current.workspaceValue
    : {};
  const externalRules = (existing.textMateRules || []).filter(
    rule => !scopeRules.some(([scope]) => rule.scope === scope)
  );
  config.update(
    "editor.tokenColorCustomizations",
    { ...existing, textMateRules: [...externalRules, ...rules] },
    vscode.ConfigurationTarget.Workspace
  );

  if (/^#[0-9A-F]{6}$/i.test(colors.SYNTAX_ERROR || "")) {
    const colorSettings = vscode.workspace.getConfiguration("workbench");
    const colorCustomizations = colorSettings.get("colorCustomizations", {});
    colorSettings.update(
      "colorCustomizations",
      {
        ...colorCustomizations,
        "editorError.foreground": colors.SYNTAX_ERROR,
      },
      vscode.ConfigurationTarget.Workspace
    );
  }
}

function activate(context) {
  applyColors(context.extensionPath);

  const diagnostics = vscode.languages.createDiagnosticCollection("chainstruct");
  context.subscriptions.push(diagnostics);

  const packagedRuntime = path.join(context.extensionPath, "runtime");
  const sourceRuntime = path.join(context.extensionPath, "..");
  const runtimeDirectory = fs.existsSync(path.join(packagedRuntime, "chainstruct_language.py"))
    ? packagedRuntime
    : sourceRuntime;
  const runner = path.join(runtimeDirectory, "chainstruct_language.py");
  const checkDocument = document => {
    if (document.languageId !== "chainstruct") return;
    const pythonPath = vscode.workspace
      .getConfiguration("chainstruct")
      .get("pythonPath", "py");
    cp.execFile(
      pythonPath,
      [runner, "--check", document.uri.fsPath],
      { windowsHide: true },
      (error, stdout) => {
        let items = [];
        try {
          items = JSON.parse(stdout || "[]");
        } catch (parseError) {
          items = [{
            line: 0,
            message: "CHAINSTRUCT checker could not read diagnostics.",
          }];
        }
        diagnostics.set(
          document.uri,
          items.map(item => {
            const line = Math.max(0, Number(item.line || 1) - 1);
            const range = new vscode.Range(line, 0, line, 1000);
            return new vscode.Diagnostic(
              range,
              item.message,
              vscode.DiagnosticSeverity.Error
            );
          })
        );
      }
    );
  };

  context.subscriptions.push(
    vscode.workspace.onDidOpenTextDocument(checkDocument),
    vscode.workspace.onDidChangeTextDocument(event => {
      clearTimeout(checkDocument.timeout);
      checkDocument.timeout = setTimeout(() => checkDocument(event.document), 350);
    }),
    vscode.workspace.onDidSaveTextDocument(checkDocument)
  );

  vscode.workspace.textDocuments.forEach(checkDocument);

  context.subscriptions.push(
    vscode.commands.registerCommand("chainstruct.check", () => {
      const document = vscode.window.activeTextEditor && vscode.window.activeTextEditor.document;
      if (document) checkDocument(document);
    }),
    vscode.commands.registerCommand("chainstruct.run", () => {
      const document = vscode.window.activeTextEditor && vscode.window.activeTextEditor.document;
      if (!document) {
        vscode.window.showInformationMessage("Open a .CHAINSTRUCT script first.");
        return;
      }
      const terminal = vscode.window.createTerminal("CHAINSTRUCT");
      const runner = path.join(context.extensionPath, "runtime", "chainstruct_language.py");
      const sourceRunner = path.join(context.extensionPath, "..", "chainstruct_language.py");
      const scriptPath = fs.existsSync(runner) ? runner : sourceRunner;
      terminal.sendText(`py "${scriptPath}" "${document.uri.fsPath}" --no-update`);
      terminal.show();
    })
  );
}

function deactivate() {}

module.exports = { activate, deactivate };
