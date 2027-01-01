import Foundation

// Keep filenames local. Never serialize a launch configuration, a key or a live lease.
enum Choices {
    static let key = "qConfirmedChoices.v1"
    static let fields: Set<String> = ["name","path","dev","ino","locked","volume","diskUUID"]
    static func store(_ roots:[[String:Any]], all:Bool, write:Bool, renew:Bool,
                      backup:Bool, in defaults:UserDefaults = .standard) {
        let rows=roots.map { $0.filter { fields.contains($0.key) } }
        let data:[String:Any]=["rows":rows,"all":all,"write":write && !backup,
                              "renew":renew && !backup,"backup":backup]
        guard !rows.isEmpty, rows.count<=128,
              let bytes=try? JSONSerialization.data(withJSONObject:data),
              bytes.count<=850*1024 else {defaults.removeObject(forKey:key);return}
        defaults.set(bytes,forKey:key)
    }
    static func load(from defaults:UserDefaults = .standard)->[String:Any]? {
        guard let bytes=defaults.data(forKey:key),bytes.count<=850*1024,
              let data=(try? JSONSerialization.jsonObject(with:bytes)) as? [String:Any],
              let rows=data["rows"] as? [[String:Any]],(1...128).contains(rows.count),
              rows.allSatisfy({Set($0.keys).isSubset(of:fields)}) else{return nil}
        return data
    }
    static func clear(in defaults:UserDefaults = .standard){defaults.removeObject(forKey:key)}
}

enum ShareState {
    static func phase(_ event:String, current:String)->String {
        if current=="正在停止"{return current}
        switch event {
        case "ready","connected": return "已连接"
        case "starting": return "连接中"
        case "retry": return "正在重连"
        case "pending": return "等待配对"
        case "error","stopped","checked": return "未连接"
        default: return current
        }
    }
    static func stopOnClose(active:Bool, checking:Bool, keep:Bool)->Bool {
        active && (checking || !keep)
    }
}
