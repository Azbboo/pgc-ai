/** Export a self-contained local prototype using the project's installed chart version. */
import { readFileSync, writeFileSync } from "node:fs";
import { resolve } from "node:path";

const dest = process.argv[2];
if (!dest) throw new Error("请指定输出位置，例如 node docs/archive/prototype/export.mjs /tmp/PGC-AI.html");
const read = file => readFileSync(new URL(file, import.meta.url), "utf8");
const library = "../../../apps/web/node_modules/lightweight-charts/";
const scriptText = code => code.replaceAll("</script>", "<\\/script>");
const html = read("index.html")
  .replace('<link rel="stylesheet" href="desk.css">', () => "<style>\n" + read("desk.css") + "\n</style>")
  .replace(/<script src="([^"]+)"><\/script>/g, (_, file) =>
    "<script>\n" + scriptText(read(file)) + "\n</script>")
  .replace("</html>", () => '<script type="text/plain" id="lightweight-charts-license">\n' +
    read(library + "LICENSE") + "</script></html>");
// Avoid overwriting a design provided by the user.
writeFileSync(resolve(dest), html, { flag: "wx" });
