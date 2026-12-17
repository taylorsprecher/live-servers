import SwiftUI

/// 911 Trans Edu — native shell for the member site at members.911transedu.net.
/// (The type name cannot start with a digit, hence "TransEduMembersApp";
/// the on-screen app name comes from CFBundleDisplayName: "911 Trans Edu".)
@main
struct TransEduMembersApp: App {
    var body: some Scene {
        WindowGroup {
            ContentView()
        }
    }
}
