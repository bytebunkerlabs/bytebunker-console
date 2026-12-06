// Zero-build ES module entrypoint for ByteBunker Console.
import * as dom from "./dom.js";
import * as api from "./api.js";
import * as dialogs from "./dialogs.js";
import * as markdown from "./markdown.js";
import * as gatewayKeys from "./gateway_keys.js";

const BBModules = { dom, api, dialogs, markdown, gatewayKeys };
if (typeof window !== "undefined") {
  window.BBModules = BBModules;
  window.dispatchEvent(new CustomEvent("bb:modules-ready", { detail: BBModules }));
  const existingHost = document.getElementById("client-keys-card");
  if (existingHost && !existingHost.childElementCount) {
    gatewayKeys.mount(existingHost);
  }
}

export default BBModules;
