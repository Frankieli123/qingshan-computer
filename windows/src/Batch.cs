using System;
using System.IO;
using System.Linq;
using System.Collections.Generic;
using System.Security.Cryptography;
using Map=System.Collections.Generic.Dictionary<string,object>;
namespace Qingshan {
internal sealed partial class Files {
    internal Map MovePlan(Map a){
        var seen=new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        var lines=new List<string>();
        using(var pin=new Pins()){
            foreach(Map part in (object[])a["items"]){
                string x=Str(part,"path"),y=Str(part,"destination");
                Require(x.Split('/')[0]==y.Split('/')[0]);
                var p=Locate(pin,x,true);var d=Locate(pin,y,true);
                Require(seen.Add(p)&&seen.Add(d)&&Path.GetExtension(p).Equals(Path.GetExtension(d),CI));
                DataName(p);DataName(d);
                Require(!Existing(pin,p,Str(part,"expected_version"),false).Dir);
                using(var f=OpenRead(p))DataHeader(f);
                NewTarget(d);
                lines.Add(p+" → "+d);
            }
        }
        Require(lines.Sum(x=>x.Length)<4000,"清单过长，请分批操作。");
        return Json.Obj("label","批量整理 "+lines.Count+" 个文件","path",String.Join(Environment.NewLine,lines),"note","只移动或改名。已完成的操作保留，返回反向清单供另行确认。");
    }
    internal Map MoveBatch(Map a,Map plan,Func<bool> live,List<Map> done){
        Require((string)MovePlan(a)["path"]==(string)plan["path"],Stale);
        foreach(Map row in (object[])a["items"]){
            if(!live())throw new OperationCanceledException();
            var r=Call("win_move",row);
            done.Insert(0,Json.Obj("path",row["destination"],"destination",row["path"],"expected_version",r["version"]));
        }
        return Json.Obj("ok",true,"completed",true,"moved",done.Count,"undo_items",done.ToArray());
    }
    sealed class Tree {
        internal SortedDictionary<string,Item> nodes=new SortedDictionary<string,Item>(StringComparer.Ordinal);
        internal long size;
        internal int count;
        internal bool Same(Tree b){
            return nodes.Count==b.nodes.Count&&nodes.All(t=>b.nodes.ContainsKey(t.Key)&&b.nodes[t.Key].Version==t.Value.Version);
        }
    }
    Tree ScanTree(string source,Action check){
        var tree=new Tree();
        var names=new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        var pending=new Queue<string>();pending.Enqueue("");
        while(pending.Count>0)using(var pin=new Pins()){
            check();
            string rel=pending.Dequeue();
            Require(rel.Split('/').Length<=20,"超过 20 层目录。");
            string p=Locate(pin,source+(rel==""?"":"/"+rel),false);
            var initial=pin.Chain(p);tree.nodes.Add(rel,initial);
            foreach(string child in Directory.EnumerateFileSystemEntries(p)){
                check();var name=Path.GetFileName(child);
                string sub=rel==""?name:rel+"/"+name;
                Require(Safe(name)&&names.Add(sub)&&names.Count<=2000,"目录含不支持的项目或超过 2000 项。");
                var item=pin.Check(child);
                if(item.Dir)pending.Enqueue(sub);
                else{
                    DataName(child);
                    using(var f=OpenRead(child))DataHeader(f);
                    tree.size=checked(tree.size+item.Size);tree.count++;tree.nodes.Add(sub,item);
                }
            }
            Require(pin.Check(p).Version==initial.Version,Stale);
        }
        return tree;
    }
    internal Map TreePlan(Map a,Action check){
        using(var pin=new Pins()){
            string x=Str(a,"path"),y=Str(a,"destination");
            Require(x.Contains("/")&&y.Contains("/"));
            var p=Locate(pin,x,false);var d=Locate(pin,y,true);
            Require(!Within(d,p)&&!Within(p,d),"源目录和目标目录不能重叠。");
            var rows=ScanTree(x,check);
            Require(rows.nodes[""].Version==Str(a,"expected_version"),Stale);
            bool existing=!Missing(d);
            Require(!existing||Object.Equals(Json.Get(a,"resume"),true),"目标已存在。请核对后使用续传。");
            var prior=existing?ScanTree(y,check):new Tree();
            foreach(var kv in prior.nodes){
                Item src;
                Require(rows.nodes.TryGetValue(kv.Key,out src)&&src.Dir==kv.Value.Dir&&(src.Dir||src.Size==kv.Value.Size),Stale);
            }
            foreach(string sub in rows.nodes.Keys)if(sub!=""){
                if(Win)Require(d.Length+sub.Length+1<248,"目标路径过长。");
                if(rows.nodes[sub].Dir)Require(!ProtectedDir.IsMatch(Path.GetFileName(sub)));
            }
            if(Win)Require(new DriveInfo(Path.GetPathRoot(d)).AvailableFreeSpace>=rows.size-prior.size,"可用空间不足。");
            return Json.Obj("label",existing?"核验并续传":"复制文件夹","path",p+Environment.NewLine+"→ "+d,
                "total_files",rows.count,"total_bytes",rows.size,"rows",rows,"prior",prior,"parent",pin.Chain(Parent(d)).Id,
                "note",String.Format("{0} 个文件，{1:N1} MiB。核验 {2} 个已有文件。保留原件，不覆盖，仅复制文件内容。",rows.count,rows.size/1048576.0,prior.count));
        }
    }
    internal Map LocalHash(Map a,Func<bool> live){
        string path=Str(a,"path"),revision=Str(a,"version");
        using(var pin=new Pins()){
            var p=Locate(pin,path,false,true);var entry=pin.Check(p);
            Require(entry.Version==revision&&!entry.Dir,Stale);
            Require(entry.Size<=256L*1024*1024,"单次摘要上限 256 MiB。");
            var digest=DigestFile(path,revision,()=>Require(live()),n=>{});
            Require(live()&&pin.Check(p).Version==revision,Stale);
            return Json.Obj("ok",true,"path",path,"version",revision,"size",entry.Size,"sha256",digest);
        }
    }
    string DigestFile(string path,string expected,Action check,Action<long> report){
        using(var pin=new Pins()){
            string p=Locate(pin,path,false,true);
            EditName(p);Require(pin.Check(p).Version==expected,Stale);
            using(var f=OpenRead(p))using(var h=SHA256.Create()){
                DataHeader(f);
                var b=new byte[1048576];int n;
                while((n=f.Read(b,0,b.Length))>0){check();h.TransformBlock(b,0,n,b,0);report(f.Position);}
                h.TransformFinalBlock(b,0,0);
                Require(pin.Check(p).Version==expected,Stale);
                return BitConverter.ToString(h.Hash).Replace("-","").ToLowerInvariant();
            }
        }
    }
    internal int CopyTree(Map a,Map plan,Action check,Action<long,long,string> progress,List<Map> done,Action folderCreated){
        var x=Str(a,"path");var y=Str(a,"destination");
        var source=(Tree)plan["rows"];var prior=(Tree)plan["prior"];
        var recheck=TreePlan(a,check);
        Require(source.Same((Tree)recheck["rows"])&&prior.Same((Tree)recheck["prior"])&&Object.Equals(plan["parent"],recheck["parent"]),Stale);
        long sum=0;
        using(var pin=new Pins()){
            foreach(var kv in source.nodes.Where(q=>q.Value.Dir)){
                check();
                var path=kv.Key==""?y:y+"/"+kv.Key;
                var p=Locate(pin,path,true);
                if(!prior.nodes.ContainsKey(kv.Key)){Call("win_mkdir",Json.Obj("path",path));folderCreated();}
                var current=pin.Chain(p);
                if(prior.nodes.ContainsKey(kv.Key))Require(current.Id==prior.nodes[kv.Key].Id,Stale);
            }
            var verified=new Dictionary<string,string>();
            foreach(var kv in source.nodes.Where(q=>!q.Value.Dir).OrderByDescending(q=>prior.nodes.ContainsKey(q.Key))){
                check();
                string src=x+"/"+kv.Key,dest=y+"/"+kv.Key;
                var v=kv.Value.Version;
                if(prior.nodes.ContainsKey(kv.Key)){
                    string dv=prior.nodes[kv.Key].Version;
                    var h=DigestFile(src,v,check,n=>progress(sum+n,sum,"copying"));
                    var other=DigestFile(dest,dv,check,n=>progress(sum+kv.Value.Size,sum+n,"verifying"));
                    Require(h==other,"同名文件内容不同，未覆盖。请选择新的目标。");
                    done.Add(Json.Obj("path",dest,"version",dv,"size",kv.Value.Size,"sha256",h));
                }else{
                    var single=Json.Obj("items",new[]{Json.Obj("path",src,"destination",dest,"expected_version",v)});
                    Copy(single,CopyPlan(single),check,(b,r,state)=>progress(sum+b,sum+r,state),done);
                }
                verified[kv.Key]=(string)done.Last()["version"];
                sum+=kv.Value.Size;progress(sum,sum,"verified");
            }
            check();
            var target=ScanTree(y,check);
            Require(source.Same(ScanTree(x,check))&&target.nodes.Keys.SequenceEqual(source.nodes.Keys)&&verified.All(v=>target.nodes[v.Key].Version==v.Value),Stale);
            return prior.count;
        }
    }
}
}
