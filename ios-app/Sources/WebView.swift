import SwiftUI
import UIKit
import WebKit

/// Identifiable wrapper so a URL (a downloaded file, or the current page)
/// can drive a SwiftUI sheet.
struct ShareItem: Identifiable {
    let id = UUID()
    let url: URL
}

/// Owns the single WKWebView for the app and publishes its state
/// (back/forward availability, loading progress, load errors, and
/// downloaded files ready to share) for the SwiftUI chrome in ContentView.
final class WebViewStore: NSObject, ObservableObject {

    static let homeURL = URL(string: "https://members.911transedu.net/members/")!
    static let homeHost = "members.911transedu.net"

    let webView: WKWebView

    @Published var canGoBack = false
    @Published var canGoForward = false
    @Published var isLoading = false
    @Published var estimatedProgress: Double = 0
    @Published var loadErrorMessage: String?
    @Published var pendingShare: ShareItem?

    private var observations: [NSKeyValueObservation] = []
    private var downloadDestinations: [ObjectIdentifier: URL] = [:]

    override init() {
        let configuration = WKWebViewConfiguration()
        // JavaScript on (modern spelling of javaScriptEnabled), inline media
        // playback on, and no user-gesture requirement for media playback so
        // the member phone / video features behave like they do in a browser.
        let webpagePreferences = WKWebpagePreferences()
        webpagePreferences.allowsContentJavaScript = true
        configuration.defaultWebpagePreferences = webpagePreferences
        configuration.allowsInlineMediaPlayback = true
        configuration.mediaTypesRequiringUserActionForPlayback = []

        webView = WKWebView(frame: .zero, configuration: configuration)
        super.init()

        webView.navigationDelegate = self
        webView.uiDelegate = self
        webView.allowsBackForwardNavigationGestures = true

        // Pull-to-refresh on the web view's scroll view.
        let refreshControl = UIRefreshControl()
        refreshControl.addTarget(self, action: #selector(pullToRefresh), for: .valueChanged)
        webView.scrollView.refreshControl = refreshControl

        observations = [
            webView.observe(\.canGoBack, options: [.initial, .new]) { [weak self] webView, _ in
                DispatchQueue.main.async { self?.canGoBack = webView.canGoBack }
            },
            webView.observe(\.canGoForward, options: [.initial, .new]) { [weak self] webView, _ in
                DispatchQueue.main.async { self?.canGoForward = webView.canGoForward }
            },
            webView.observe(\.isLoading, options: [.initial, .new]) { [weak self] webView, _ in
                DispatchQueue.main.async { self?.isLoading = webView.isLoading }
            },
            webView.observe(\.estimatedProgress, options: [.initial, .new]) { [weak self] webView, _ in
                DispatchQueue.main.async { self?.estimatedProgress = webView.estimatedProgress }
            }
        ]

        webView.load(URLRequest(url: Self.homeURL))
    }

    // MARK: - Toolbar actions

    func goBack() {
        webView.goBack()
    }

    func goForward() {
        webView.goForward()
    }

    func reload() {
        webView.reload()
    }

    /// Retry after a failed load: reload the current page, or the home page
    /// if the very first load never got a URL.
    func retry() {
        loadErrorMessage = nil
        if webView.url == nil {
            webView.load(URLRequest(url: Self.homeURL))
        } else {
            webView.reload()
        }
    }

    func shareCurrentPage() {
        if let url = webView.url {
            pendingShare = ShareItem(url: url)
        }
    }

    @objc private func pullToRefresh() {
        webView.reload()
    }

    private func recordLoadError(_ error: Error) {
        // Ignore cancellations (e.g. a reload superseding an in-flight load,
        // or a navigation we cancelled to hand a link to Safari).
        let nsError = error as NSError
        if nsError.domain == NSURLErrorDomain && nsError.code == NSURLErrorCancelled {
            return
        }
        loadErrorMessage = error.localizedDescription
    }
}

// MARK: - Navigation policy

extension WebViewStore: WKNavigationDelegate {

    func webView(_ webView: WKWebView,
                 decidePolicyFor navigationAction: WKNavigationAction,
                 decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        // Explicit download links (Content-Disposition / download attribute).
        if navigationAction.shouldPerformDownload {
            decisionHandler(.download)
            return
        }

        guard let url = navigationAction.request.url else {
            decisionHandler(.allow)
            return
        }

        // A tapped link to another host leaves the app for Safari. Redirects,
        // form posts and other programmatic navigations are NOT intercepted,
        // so sign-in and payment flows that pass through other hosts still
        // work inside the web view. New-window links (target=_blank /
        // window.open) have a nil targetFrame and are handled in
        // createWebViewWith below.
        if navigationAction.targetFrame != nil,
           navigationAction.navigationType == .linkActivated,
           let host = url.host, host != Self.homeHost {
            decisionHandler(.cancel)
            UIApplication.shared.open(url)
            return
        }

        decisionHandler(.allow)
    }

    func webView(_ webView: WKWebView,
                 decidePolicyFor navigationResponse: WKNavigationResponse,
                 decisionHandler: @escaping (WKNavigationResponsePolicy) -> Void) {
        // Anything WebKit cannot render inline (PDFs the site serves as
        // downloads, zips, etc.) becomes a download; the finished file is
        // handed to a share sheet in downloadDidFinish.
        decisionHandler(navigationResponse.canShowMIMEType ? .allow : .download)
    }

    func webView(_ webView: WKWebView,
                 navigationAction: WKNavigationAction,
                 didBecome download: WKDownload) {
        download.delegate = self
    }

    func webView(_ webView: WKWebView,
                 navigationResponse: WKNavigationResponse,
                 didBecome download: WKDownload) {
        download.delegate = self
    }

    func webView(_ webView: WKWebView, didStartProvisionalNavigation navigation: WKNavigation!) {
        loadErrorMessage = nil
    }

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        webView.scrollView.refreshControl?.endRefreshing()
    }

    func webView(_ webView: WKWebView,
                 didFailProvisionalNavigation navigation: WKNavigation!,
                 withError error: Error) {
        webView.scrollView.refreshControl?.endRefreshing()
        recordLoadError(error)
    }

    func webView(_ webView: WKWebView,
                 didFail navigation: WKNavigation!,
                 withError error: Error) {
        webView.scrollView.refreshControl?.endRefreshing()
        recordLoadError(error)
    }
}

// MARK: - Downloads

extension WebViewStore: WKDownloadDelegate {

    func download(_ download: WKDownload,
                  decideDestinationUsing response: URLResponse,
                  suggestedFilename: String,
                  completionHandler: @escaping (URL?) -> Void) {
        let destination = FileManager.default.temporaryDirectory
            .appendingPathComponent(suggestedFilename)
        try? FileManager.default.removeItem(at: destination)
        downloadDestinations[ObjectIdentifier(download)] = destination
        completionHandler(destination)
    }

    func downloadDidFinish(_ download: WKDownload) {
        guard let url = downloadDestinations.removeValue(forKey: ObjectIdentifier(download)) else {
            return
        }
        DispatchQueue.main.async { [weak self] in
            self?.pendingShare = ShareItem(url: url)
        }
    }

    func download(_ download: WKDownload,
                  didFailWithError error: Error,
                  resumeData: Data?) {
        downloadDestinations.removeValue(forKey: ObjectIdentifier(download))
    }
}

// MARK: - UI delegate (new windows + media capture for the member phone)

extension WebViewStore: WKUIDelegate {

    /// target=_blank / window.open: same-host pages load in the existing web
    /// view; other hosts open in Safari. Returning nil tells WebKit we
    /// handled the new-window request ourselves.
    func webView(_ webView: WKWebView,
                 createWebViewWith configuration: WKWebViewConfiguration,
                 for navigationAction: WKNavigationAction,
                 windowFeatures: WKWindowFeatures) -> WKWebView? {
        guard let url = navigationAction.request.url else { return nil }
        if url.host == Self.homeHost {
            webView.load(navigationAction.request)
        } else {
            UIApplication.shared.open(url)
        }
        return nil
    }

    /// Auto-grant camera/microphone capture to the member site itself so the
    /// WebRTC member phone works without a prompt on every call; any other
    /// origin gets the normal system prompt.
    func webView(_ webView: WKWebView,
                 requestMediaCapturePermissionFor origin: WKSecurityOrigin,
                 initiatedByFrame frame: WKFrameInfo,
                 type: WKMediaCaptureType,
                 decisionHandler: @escaping (WKPermissionDecision) -> Void) {
        decisionHandler(origin.host == Self.homeHost ? .grant : .prompt)
    }
}

// MARK: - SwiftUI wrapper

struct WebView: UIViewRepresentable {
    @ObservedObject var store: WebViewStore

    func makeUIView(context: Context) -> WKWebView {
        store.webView
    }

    func updateUIView(_ uiView: WKWebView, context: Context) {
        // The store owns the web view and its lifecycle; nothing to sync.
    }
}
