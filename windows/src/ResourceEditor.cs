using System;
using System.Collections.Generic;
using System.Drawing;
using System.Linq;
using System.Text.RegularExpressions;
using System.Windows.Forms;

namespace Qingshan {
// The dashboard keeps only these non-secret references in memory. No credential
// fields, free-form commands, user-entered executable paths or auto-connect.
internal sealed class ResourceRow {
    internal readonly string Type,Label,Profile,Region,Instance,Extra,Spec;
    internal bool Advanced{get{return Type=="ali_core"||Type=="tc_account"||Type=="ssh_workspace";}}
    internal bool Account{get{return Type=="ali_core"||Type=="tc_account";}}
    internal ResourceRow(string type,string label,string profile,string region,string instance,string extra=""){
        var fields=new[]{type,label,profile,region,instance,extra};
        if(fields.Any(v=>v==null||v.IndexOfAny(new[]{'|','\r','\n'})>=0)||fields.Take(3).Any(String.IsNullOrWhiteSpace))
            throw new ArgumentException();
        Type=type;Label=label;Profile=profile;
        bool shell=type=="ssh"||type=="ssh_workspace";
        bool needInstance=type=="ali"||type=="tencent"||type=="ali_core";
        bool needExtra=type=="ali_core"||type=="ssh_workspace";
        if(!(shell||needInstance||type=="tc_account")||
            (shell?region!="":String.IsNullOrWhiteSpace(region))||
            (needInstance?String.IsNullOrWhiteSpace(instance):instance!="")||
            (needExtra?String.IsNullOrWhiteSpace(extra):extra!="")||extra.Length>512)
            throw new ArgumentException();
        Region=region;Instance=instance;Extra=extra;
        Spec=String.Join("|",Advanced?fields:fields.Take(type=="ssh"?3:5).ToArray());
    }
    internal static ResourceSet Selection(IEnumerable<ResourceRow> rows){
        var items=rows.ToArray();
        if(items.Length<1||items.Length>32)throw new ArgumentException();
        var result=new ResourceSet(String.Join("\n",items.Select(x=>x.Spec)));
        if(result.Count!=items.Length)throw new ArgumentException();
        return result;
    }
    public override string ToString(){
        string provider=Type=="ali_core"?"阿里云 · 账号":Type=="tc_account"?"腾讯云 · 账号":Type=="ssh_workspace"?"SSH · 工作区":
            Type=="ssh"?"SSH · uptime":Type=="ali"?"阿里云 · 单实例":"腾讯云 · 单实例";
        return "  "+provider+"    "+Label+"    "+Profile+(Region==""?"":"    "+Region)+
            (Instance==""?"":"    "+Instance)+(Extra==""?"":"    "+Extra);
    }
}

internal sealed class ResourceEditor:Surface {
    static readonly string[] types={"ali","tencent","ssh","ali_core","tc_account","ssh_workspace"};
    readonly ComboBox kind;
    readonly TextBox label,profile,region,instance,extra;
    readonly Label hint,scope,profileName,regionName,instanceName,extraName,error;
    readonly ResourceRow[] other;
    string previous;
    internal ResourceRow Selection{get;private set;}
    const int WidthBase=674;
    internal ResourceEditor(ResourceRow edit,IEnumerable<ResourceRow> existing):base(edit==null?"添加资源":"编辑资源",WidthBase,582){
        other=existing.Where(item=>item!=edit).ToArray();
        FormBorderStyle=FormBorderStyle.Sizable;
        L("选择本次授权范围",26,13,596,35,14,true);
        L("显示名称会提供给 ChatGPT。请使用本机已有的配置，不要填写密码、密钥或令牌。",27,52,622,26,9.5f,false,sub);
        L("资源类型",27,89,114,29,9.5f,true);
        kind=Put(new ComboBox{DropDownStyle=ComboBoxStyle.DropDownList,AccessibleName="资源类型"},150,90,495,29);
        kind.Items.AddRange(new object[]{"阿里云 ECS · 单实例状态","腾讯云 CVM · 单实例状态","SSH 主机 · 仅 uptime",
            "阿里云 Core · 账号管理","腾讯云 · 账号管理","SSH · 远端工作区"});
        L("显示名称",27,132,118,29,9.5f,true);
        label=Input("显示名称",132,32);
        profileName=L("本机配置名",27,174,118,29,9.5f,true);
        profile=Input("本机配置名或 SSH 别名",174,64);
        regionName=L("地域",27,216,118,29,9.5f,true);
        region=Input("地域",216,40);
        instanceName=L("实例 ID",27,258,118,29,9.5f,true);
        instance=Input("实例 ID",258,80);
        extraName=L("本机 Core 地址",27,300,122,29,9.5f,true);
        extra=Input("本机 Core 地址",300,512);
        hint=L("",27,340,618,65,9.3f,false,sub);
        scope=L("",27,408,618,52,9.4f,true,teal);
        error=L("",27,462,618,52,9.1f,true,rust);
        error.AccessibleName="输入提示";
        var cancel=B("取消",379,522,116,38,()=>Close());
        var save=B(edit==null?"加入列表":"保存修改",509,522,136,38,Save,teal,Color.White);
        CancelButton=cancel;
        if(edit!=null){
            label.Text=edit.Label;profile.Text=edit.Profile;region.Text=edit.Region;
            instance.Text=edit.Instance;extra.Text=edit.Extra;
        }
        kind.SelectedIndex=edit==null?0:Array.IndexOf(types,edit.Type);
        RefreshKind();
        kind.SelectedIndexChanged+=(sender,args)=>RefreshKind();
        foreach(var c in new Control[]{kind,label,profile,region,instance,extra,hint,scope,error})
            c.Anchor=AnchorStyles.Top|AnchorStyles.Left|AnchorStyles.Right;
        cancel.Anchor=save.Anchor=AnchorStyles.Top|AnchorStyles.Right;
        ActiveControl=label;StartPosition=FormStartPosition.CenterParent;
        Finish();
        // Keep every input and button reachable on small displays and at high DPI.
        Shown+=(s,e)=>{
            var area=Screen.FromControl(this).WorkingArea;
            MinimumSize=new Size(Math.Min(Width,area.Width),Math.Min(Height,area.Height));
        };
    }
    TextBox Input(string title,int y,int max){
        return Put(new TextBox{MaxLength=max,AccessibleName=title,BorderStyle=BorderStyle.FixedSingle},150,y+2,495,28);
    }
    void RefreshKind(){
        error.Text="";
        if(kind.SelectedIndex<0)return;
        string type=types[kind.SelectedIndex];
        bool core=type=="ali_core",account=type=="tc_account",workspace=type=="ssh_workspace";
        bool ssh=type=="ssh"||workspace;
        if(previous!=null&&previous!=type){
            extra.Clear();
            bool same=(previous=="ali"||previous=="ali_core")&&(type=="ali"||core)||
                      (previous=="tencent"||previous=="tc_account")&&(type=="tencent"||account)||
                      (previous=="ssh"||previous=="ssh_workspace")&&ssh;
            if(!same){profile.Clear();region.Clear();instance.Clear();}
        }
        previous=type;
        profileName.Text=ssh?"SSH 主机别名":"本机配置名";
        regionName.Text=core||account?"默认地域":"地域";
        regionName.Enabled=region.Enabled=!ssh;
        instanceName.Enabled=instance.Enabled=!ssh&&!account;
        instanceName.Text=core?"默认 ECS ID":"实例 ID";
        if(!region.Enabled)region.Clear();
        if(!instance.Enabled)instance.Clear();
        extraName.Text=extra.AccessibleName=workspace?"远端工作区":"本机 Core 地址";
        extraName.Visible=extra.Visible=extra.Enabled=core||workspace;
        scope.ForeColor=core||account||workspace?rust:teal;
        if(core){
            hint.Text="填写阿里云 CLI 配置、地域和 i- 开头的实例 ID。请从已授权的本机 Core 代理复制地址，例如 http://127.0.0.1:8080/accounts/123456/id/demo/mcp。";
            scope.Text="账号级授权。Core 操作可涉及其他云资源，范围由代理的账号权限决定。请核对代理和 CLI 的账号。变更和敏感操作需在本机逐次确认。";
        }else if(account){
            hint.Text="填写腾讯云 CLI 的配置名，例如 office。默认地域可填 ap-shanghai，无需实例 ID。";
            scope.Text="账号级授权。可按账号权限访问多个地域的资源，包括云主机和域名解析。变更需在本机逐次确认。";
        }else if(workspace){
            hint.Text="选择已验证的 OpenSSH 别名。远端 Linux 需有 Python 3。请填非 root 账号拥有的独立目录，例如 /srv/qingshan，目录权限为 0700。";
            scope.Text="允许预设主机检查、列目录和读取工作区内的普通文本。写入远端文本前须在本机逐次确认。";
        }else{
            hint.Text=ssh?"使用 OpenSSH 中已配置并验证过的主机别名，例如 home-nas。地域和实例 ID 无需填写。":
                type=="ali"?"需已配置阿里云 CLI。可填 office、cn-hangzhou 和 i- 开头的实例 ID。":
                "需已配置腾讯云 CLI。可填 office、ap-shanghai 和 ins- 开头的实例 ID。";
            scope.Text=ssh?"只读。仅允许查询这台主机的 uptime。":"只读。仅允许查询此实例的运行状态。";
        }
    }
    void Save(){
        try{
            if(kind.SelectedIndex<0){error.Text="请选择资源类型。";return;}
            string type=types[kind.SelectedIndex];
            if(new[]{label,profile,region,instance,extra}.Any(field=>field.Text.IndexOfAny(new[]{'|','\r','\n'})>=0)){
                error.Text="请移除竖线和换行符。";return;
            }
            string value=extra.Text.Trim();
            if(type=="ali_core"){
                var m=Regex.Match(value,@"\Ahttp://127[.]0[.]0[.]1:([1-9][0-9]{3,4})/accounts/[0-9]{1,32}/id/[A-Za-z0-9_-]{1,128}/mcp\z");
                if(!m.Success||Int32.Parse(m.Groups[1].Value)<1024||Int32.Parse(m.Groups[1].Value)>65535){
                    error.Text="请复制本机 Core 地址。仅支持 127.0.0.1，端口 1024 至 65535，地址末尾为 /mcp。";extra.Focus();return;
                }
            }
            if(type=="ssh_workspace"&&(!Regex.IsMatch(value,@"\A/(?:home/[A-Za-z0-9_.-]+|srv|data|opt)/[a-zA-Z0-9_-][A-Za-z0-9_./-]*\z")||
                value.Split('/').Skip(1).Any(part=>part.Length==0||part.StartsWith(".")))){
                error.Text="请填写 /srv、/data、/opt 或 /home/用户名 下的独立子目录，不含隐藏目录、空格或结尾斜线。";extra.Focus();return;
            }
            var row=new ResourceRow(type,label.Text.Trim(),profile.Text.Trim(),region.Text.Trim(),instance.Text.Trim(),value);
            ResourceRow.Selection(other.Concat(new[]{row}));
            Selection=row;DialogResult=DialogResult.OK;
        }catch(ArgumentException){
            error.Text="请核对必填项与重复项。配置名用英文、数字、点、下划线或短横线，开头用英文或数字。";
        }
    }
}

// Summarize the entire session. Any later write or sensitive operation needs
// its own local approval and is never authorized by this initial dialog.
internal sealed class ResourceReview:Surface {
    internal ResourceReview(List<ResourceRow> rows,string suffix):base("确认本次云与 SSH 授权",704,465){
        L("请核对这 "+rows.Count+" 项资源",26,17,650,31,14,true);
        L("隧道尾号 "+suffix+"。请确认只关联了可信工作区。最长 24 小时，不自动续期。",27,56,648,30,9.4f,false,sub);
        var view=Put(new TextBox{Multiline=true,ReadOnly=true,ScrollBars=ScrollBars.Vertical,
            AccessibleName="本次授权清单",ForeColor=dark,BackColor=soft,BorderStyle=BorderStyle.FixedSingle,
            Text=String.Join(Environment.NewLine,rows.Select(row=>row.ToString()))},27,96,650,142);
        view.Select(0,0);
        var notes=new List<string>();
        if(rows.Any(row=>row.Account))notes.Add("账号级授权可能涉及多个实例和地域。实际范围由所选云账号和代理权限决定。");
        if(rows.Any(row=>row.Type=="ssh_workspace"))notes.Add("SSH 工作区允许主机检查和指定目录的文本读写。");
        if(rows.Any(row=>!row.Advanced))notes.Add("单实例和 SSH uptime 项仍仅提供状态查询。");
        notes.Add("查询结果会提供给 ChatGPT。本机文件和桌面保持关闭。");
        L(String.Join(Environment.NewLine,notes),27,245,650,92,9.3f,false,sub);
        bool advanced=rows.Any(row=>row.Advanced);
        L(advanced?"云端变更、敏感操作和工作区写入须在本机逐次确认。":"本次为只读会话。",27,341,650,36,10,true,advanced?rust:teal);
        var cancel=B("取消",400,395,112,40,()=>Close());
        B("确认连接",524,395,153,40,()=>{DialogResult=DialogResult.OK;},teal,Color.White);
        CancelButton=cancel;AcceptButton=cancel;ActiveControl=cancel;
        StartPosition=FormStartPosition.CenterParent;Finish();
    }
}
}
