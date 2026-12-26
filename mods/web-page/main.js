// One web page that fills its block: props {url}. tools/html-overlay/herdr-html opens it over a tab.
// With {tab, asks: true} the page waits for an answer; the shared value "web-page.asks",
// { tab id: overlay id }, tells the other mods (the column Tasks shows such a tab as waiting).
import { View, div } from "gpui-kit";
import { native_web } from "gpui-component";
import { checking, props, setShared, shared } from "herdr";

const ASKS = "web-page.asks";

export default class WebPage extends View {
  init() {
    const { tab, asks, overlay } = props() ?? {};
    if (!asks || !tab || !overlay || checking()) return;
    this.asks = { tab, overlay };
    setShared(ASKS, { ...shared(ASKS), [tab]: overlay });
  }

  async close() {
    const { [this.asks?.tab]: mine, ...others } = shared(ASKS) ?? {};
    if (this.asks && mine === this.asks.overlay) setShared(ASKS, others);
  }

  render() {
    const url = props()?.url;
    return url ? div().size_full().child(native_web(url)) : div().p(12).child("web-page: no url");
  }
}
