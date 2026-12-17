import SwiftUI
import UIKit

/// Full-screen member site with a slim native toolbar:
/// back / forward / reload / share, a loading progress bar,
/// and a native error view with Retry when a page fails to load.
/// (Pull-to-refresh is wired to the web view's scroll view in WebViewStore.)
struct ContentView: View {
    @StateObject private var store = WebViewStore()

    var body: some View {
        ZStack {
            WebView(store: store)

            if store.isLoading && store.estimatedProgress < 1 {
                VStack(spacing: 0) {
                    ProgressView(value: store.estimatedProgress)
                        .progressViewStyle(.linear)
                    Spacer()
                }
            }

            if let message = store.loadErrorMessage, !store.isLoading {
                errorView(message: message)
            }
        }
        .safeAreaInset(edge: .bottom) {
            toolbar
        }
        .sheet(item: $store.pendingShare) { item in
            ActivityView(activityItems: [item.url])
        }
    }

    private var toolbar: some View {
        HStack {
            Button {
                store.goBack()
            } label: {
                Image(systemName: "chevron.backward")
                    .imageScale(.large)
            }
            .disabled(!store.canGoBack)

            Spacer()

            Button {
                store.goForward()
            } label: {
                Image(systemName: "chevron.forward")
                    .imageScale(.large)
            }
            .disabled(!store.canGoForward)

            Spacer()

            Button {
                store.reload()
            } label: {
                Image(systemName: "arrow.clockwise")
                    .imageScale(.large)
            }

            Spacer()

            Button {
                store.shareCurrentPage()
            } label: {
                Image(systemName: "square.and.arrow.up")
                    .imageScale(.large)
            }
        }
        .padding(.horizontal, 28)
        .padding(.vertical, 10)
        .background(.bar)
    }

    private func errorView(message: String) -> some View {
        VStack(spacing: 12) {
            Image(systemName: "wifi.exclamationmark")
                .font(.largeTitle)
                .foregroundStyle(.secondary)
            Text("Page failed to load")
                .font(.headline)
            Text(message)
                .font(.subheadline)
                .foregroundStyle(.secondary)
                .multilineTextAlignment(.center)
            Button("Retry") {
                store.retry()
            }
            .buttonStyle(.borderedProminent)
            .padding(.top, 4)
        }
        .padding(24)
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .background(Color(.systemBackground))
    }
}

/// UIActivityViewController wrapper used for the page-share button and for
/// handing downloaded files to the share sheet.
struct ActivityView: UIViewControllerRepresentable {
    let activityItems: [Any]

    func makeUIViewController(context: Context) -> UIActivityViewController {
        UIActivityViewController(activityItems: activityItems, applicationActivities: nil)
    }

    func updateUIViewController(_ uiViewController: UIActivityViewController, context: Context) {
        // One-shot presentation; nothing to update.
    }
}

struct ContentView_Previews: PreviewProvider {
    static var previews: some View {
        ContentView()
    }
}
