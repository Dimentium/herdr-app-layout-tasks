// One web page that fills its block: props {url}. tools/html-overlay/herdr-html opens it over a tab.
import { View, div } from "gpui-kit";
import { native_web } from "gpui-component";
import { props } from "herdr";

export default class WebPage extends View {
  render() {
    const url = props()?.url;
    return url ? div().size_full().child(native_web(url)) : div().p(12).child("web-page: no url");
  }
}
