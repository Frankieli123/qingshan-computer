using System;
using System.IO;
using System.IO.Compression;
using System.Linq;
using System.Security.Cryptography;
using System.Text;
using System.Collections.Generic;
using System.Diagnostics;
using System.Text.RegularExpressions;
using Map=System.Collections.Generic.Dictionary<string,object>;

namespace Qingshan {
internal sealed partial class Files {
    internal Map Capacity(){
        var list=new List<Map>();
        var missing=new List<string>();
        foreach(var volume in roots.GroupBy(x=>Path.GetPathRoot(x.Value),StringComparer.OrdinalIgnoreCase)){
            try{
                var d=new DriveInfo(volume.Key);
                if(!d.IsReady)throw new IOException();
                list.Add(Json.Obj("locations",volume.Select(x=>x.Key).ToArray(),"total_bytes",d.TotalSize,
                    "used_bytes",d.TotalSize-d.TotalFreeSpace,"available_bytes",d.AvailableFreeSpace,"free_bytes",d.TotalFreeSpace));
            }catch{missing.AddRange(volume.Select(x=>x.Key));}
        }
        return Json.Obj("ok",true,"filesystems",list,"partial",missing.Count>0,"unavailable",missing);
    }
    internal Map Scan(Map a,bool storage,Func<bool> active) {
        return Checked(()=>{
            var root=Str(a,"path");
            string query=Str(a,"query",""),ext=Str(a,"extension",""),sort=Str(a,"sort","name");
            Require((query==""||query.Length>=2&&VisibleFile(query))&&(ext==""||Regex.IsMatch(ext,@"\A[A-Za-z0-9]{1,16}\z")),Invalid);
            int maxDepth=a.ContainsKey("max_depth")?(int)Num(a,"max_depth"):6;
            var key=storage?"top_limit":"limit";
            int limit=a.ContainsKey(key)?(int)Num(a,key):storage?15:20;
            Require(maxDepth>=1&&maxDepth<=8&&limit>=1&&limit<=20,Invalid);
            var watch=Stopwatch.StartNew();
            var q=new Queue<Tuple<string,int,string>>();
            q.Enqueue(Tuple.Create(root,0,""));
            var matches=new List<Map>();
            var dirs=new Dictionary<string,long>();
            long bytes=0;
            int seen=0,errors=0,count=0,dirCount=0,skipped=0;
            bool halted=false,partial=false;
            while(q.Count>0&&!halted) {
                var item=q.Dequeue();
                using(var pin=new Pins()){
                    string p;
                    try{p=Locate(pin,item.Item1,false);pin.Chain(p);}catch{if(item.Item2==0)throw;errors++;continue;}
                    try{
                        foreach(string child in Directory.EnumerateFileSystemEntries(p)){
                            if(seen>=12000||watch.ElapsedMilliseconds>=4000){halted=partial=true;break;}
                            if(++seen%32==1&&!active())throw new OperationCanceledException();
                            var name=Path.GetFileName(child);
                            if(!VisibleFile(name)||Win&&p.Equals(Path.Combine(Path.GetPathRoot(p),"Users"),CI)&&!child.Equals(Profile,CI)){skipped++;continue;}
                            Item st;long when;
                            try{st=pin.Check(child);if(st.Dir&&!Safe(name)){skipped++;continue;}when=new DateTimeOffset(File.GetLastWriteTimeUtc(child)).ToUnixTimeSeconds();}catch{errors++;continue;}
                            var rel=item.Item1+"/"+name;
                            if(st.Dir){
                                dirCount++;
                                string top=item.Item2==0?rel:item.Item3;
                                if(!dirs.ContainsKey(top))dirs[top]=0;
                                if(item.Item2>=maxDepth)partial=true;
                                else q.Enqueue(Tuple.Create(rel,item.Item2+1,top));
                            }else{
                                bytes+=st.Size;count++;
                                if(item.Item3!="")dirs[item.Item3]+=st.Size;
                            }
                            if(storage&&st.Dir||query!=""&&name.IndexOf(query,CI)<0||
                                ext!=""&&(st.Dir||!Path.GetExtension(child).Equals("."+ext,CI))||
                                a.ContainsKey("min_bytes")&&(st.Dir||st.Size<Num(a,"min_bytes"))||
                                when<Num(a,"modified_since"))continue;
                            matches.Add(Json.Obj("path",rel,"version",st.Version,"modified_at",when,"type",st.Dir?"directory":"file","size",st.Dir?null:(object)st.Size));
                        }
                    }catch(IOException){errors++;}catch(UnauthorizedAccessException){errors++;}
                }
            }
            Require(active());
            var result=Json.Obj("ok",true,"path",root,"partial",partial||errors>0,"excluded_entries",skipped,"entries_examined",seen,"inaccessible_entries",errors);
            var ordered=matches.OrderByDescending(x=>storage||sort=="largest"?Convert.ToInt64(x["size"]):sort=="newest"?(long)x["modified_at"]:0).ThenBy(x=>(string)x["path"],StringComparer.Ordinal).Take(limit).ToArray();
            if(storage){
                result["visible_files"]=count;result["visible_directories"]=dirCount;result["logical_bytes"]=bytes;
                result["largest_files"]=ordered;
                result["largest_subfolders"]=dirs.OrderByDescending(x=>x.Value).Take(limit).Select(x=>Json.Obj("path",x.Key,"logical_bytes",x.Value)).ToArray();
                result["note"]="可见文件逻辑大小。实际可释放空间可能不同。";
            }else{
                result["matches"]=ordered;result["matching_entries_seen"]=matches.Count;result["more_matches"]=matches.Count>limit;
            }
            return result;
        });
    }
    internal Map Document(Map a,Action<string> run){
        using(var pin=new Pins()){
            string p=Locate(pin,Str(a,"path"),false);
            var st=pin.Check(p);
            Require(!st.Dir&&st.Version==Str(a,"expected_version"),Stale);
            DataName(p);
            if(Str(a,"action")=="open")Require(new[]{".txt",".md",".csv",".tsv"}.Contains(Path.GetExtension(p).ToLowerInvariant()));
            using(var f=OpenRead(p)){
                DataHeader(f);
                Require(pin.Check(p).Version==st.Version,Stale);
                if(run!=null)run(p);
            }
            return Json.Obj("path",p,"label",Str(a,"action")=="open"?"记事本打开":"资源管理器定位","note","仅打开指定的普通文件或显示其位置。");
        }
    }
    internal Map CopyPlan(Map a){
        using(var pin=new Pins()){
            var targets=new HashSet<string>(StringComparer.OrdinalIgnoreCase);
            var lines=new List<string>();
            var space=new Dictionary<string,long>(StringComparer.OrdinalIgnoreCase);
            foreach(Map part in (object[])a["items"]){
                var src=Locate(pin,Str(part,"path"),false);
                var dest=Locate(pin,Str(part,"destination"),true);
                Require(targets.Add(dest)&&Path.GetExtension(src).Equals(Path.GetExtension(dest),CI));
                DataName(src);DataName(dest);NewTarget(dest);
                var i=pin.Check(src);
                Require(!i.Dir&&i.Version==Str(part,"expected_version"),Stale);
                string vol=Path.GetPathRoot(dest);
                if(!space.ContainsKey(vol))space[vol]=0;
                space[vol]+=i.Size;
                if(Win)Require(space[vol]<=new DriveInfo(vol).AvailableFreeSpace,"目标盘可用空间不足。");
                lines.Add(src+" → "+dest);
            }
            Require(lines.Sum(x=>x.Length)<4000,"清单过长，请分批选择文件。");
            return Json.Obj("label","复制并校验","total_bytes",space.Values.Sum(),"path",String.Join(Environment.NewLine,lines),
               "note","按清单复制文件内容，保留原件。逐件回读校验，不覆盖。不会迁移文件标签或其他附加数据。");
        }
    }
    internal void Copy(Map a,Map preview,Action gate,Action<long,long,string> progress,List<Map> done){
        Require((string)CopyPlan(a)["path"]==(string)preview["path"],Stale);
        long total=0,readBack=0;
        foreach(Map part in (object[])a["items"])using(var pin=new Pins()){
            gate();
            string path=Str(part,"destination"),src=Locate(pin,Str(part,"path"),false),dest=Locate(pin,path,true);
            string expected=Str(part,"expected_version");
            var tmp=Path.Combine(Parent(dest),".qs-"+Key()+".tmp");
            bool staged=false;
            string digest;
            long before=Win?new DriveInfo(Path.GetPathRoot(dest)).AvailableFreeSpace:0;
            using(var from=OpenRead(src))try{
                DataHeader(from);Require(pin.Check(src).Version==expected,Stale);
                using(var to=new FileStream(tmp,FileMode.CreateNew,FileAccess.ReadWrite,FileShare.None))
                using(var hash=SHA256.Create()){
                    staged=true;
                    byte[] b=new byte[1048576];int n;
                    while((n=from.Read(b,0,b.Length))>0){
                        gate();hash.TransformBlock(b,0,n,b,0);to.Write(b,0,n);total+=n;progress(total,readBack,"copying");
                    }
                    hash.TransformFinalBlock(b,0,0);
                    byte[] sum=hash.Hash;digest=BitConverter.ToString(sum).Replace("-","").ToLowerInvariant();
                    to.Flush(true);to.Position=0;hash.Initialize();
                    while((n=to.Read(b,0,b.Length))>0){gate();hash.TransformBlock(b,0,n,b,0);readBack+=n;progress(total,readBack,"verifying");}
                    hash.TransformFinalBlock(b,0,0);
                    Require(to.Length==from.Length&&hash.Hash.SequenceEqual(sum),"副本校验失败。");
                }
                gate();Require(pin.Check(src).Version==expected,Stale);
                var stamp=pin.Check(tmp,false,true);
                NewTarget(dest);
                File.Move(tmp,dest);staged=false;
                var final=pin.Check(dest);
                Require((!Win||final.Id==stamp.Id)&&from.Length==final.Size,Stale);
                var entry=Json.Obj("path",path,"size",final.Size,"version",final.Version,"sha256",digest);
                done.Add(entry);
                if(Win){
                    entry["available_before"]=before;
                    entry["available_after"]=new DriveInfo(Path.GetPathRoot(dest)).AvailableFreeSpace;
                }
                progress(total,readBack,"verified");
            }finally{if(staged)try{File.Delete(tmp);}catch{}}
        }
    }
}
}
