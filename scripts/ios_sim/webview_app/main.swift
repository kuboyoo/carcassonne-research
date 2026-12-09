// iPhone の Safari 以外のブラウザ（Edge・Chrome・Firefox など）と同じ作りの、点検用の小さなアプリ。
// iPhone のブラウザは Apple の決まりで中身が全部 WebKit で、アプリの中に WKWebView を置いて動く（Safari だけは Safari 本体）。
// 2026-12-08 落ちる動画のブラウザが iPhone の Edge だったので、Safari とは別に、この作りでも対戦ページが落ちないかを確かめる
// （scripts/ios_sim/run.sh webview <UA>。起動の引数 -url と -ua で開くページと名乗りを渡す）。
import UIKit
import WebKit

final class ViewController: UIViewController, WKNavigationDelegate {
    private var webView: WKWebView!

    override func loadView() {
        let config = WKWebViewConfiguration()
        config.allowsInlineMediaPlayback = true
        webView = WKWebView(frame: .zero, configuration: config)
        webView.navigationDelegate = self
        let args = UserDefaults.standard
        if let ua = args.string(forKey: "ua"), !ua.isEmpty { webView.customUserAgent = ua }
        view = webView
        if let s = args.string(forKey: "url"), let url = URL(string: s) {
            webView.load(URLRequest(url: url))
        }
    }

    // 画面の処理（WebContent）が落ちたとき（iPhone ではメモリ超過）。ブラウザのアプリと同じく読み込み直す。
    // 点検のページは前回の途中で落ちたことを sessionStorage で知り、run.sh に「reloaded」と知らせる
    func webViewWebContentProcessDidTerminate(_ webView: WKWebView) {
        NSLog("webview-host: WebContent terminated, reloading")
        webView.reload()
    }
}

@main
final class AppDelegate: UIResponder, UIApplicationDelegate {
    var window: UIWindow?

    func application(_ application: UIApplication,
                     didFinishLaunchingWithOptions launchOptions: [UIApplication.LaunchOptionsKey: Any]?) -> Bool {
        window = UIWindow(frame: UIScreen.main.bounds)
        window?.rootViewController = ViewController()
        window?.makeKeyAndVisible()
        return true
    }
}
