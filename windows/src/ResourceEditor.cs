using System;
using System.Collections.Generic;
using System.Linq;
using System.Windows.Forms;

namespace Qingshan {
// The dashboard keeps only these non-secret references in memory. No credential
// fields, free-form commands, user-entered executable paths or auto-connect.
internal sealed class ResourceRow {
    internal readonly string Type,Label,Profile,Region,Instance,Spec;
    internal ResourceRow(string type,string label,string profile,string region,string instance){
        Type=type;Label=label;Profile=profile;
        Region=type=="ssh"?"":region;
        Instance=type=="ssh"?"":instance;
        var parts=Type=="ssh"?new[]{Type,Label,Profile}:new[]{Type,Label,Profile,Region,Instance};
        if(parts.Any(v=>String.IsNullOrWhiteSpace(v)||v.IndexOfAny(new[]{'|','\r','\n'})>=0))
            throw new ArgumentException();
        Spec=String.Join("|",parts);
    }
    internal static ResourceSet Selection(IEnumerable<ResourceRow> rows){
        var items=rows.ToArray();
        if(items.Length<1||items.Length>32)throw new ArgumentException();
        var result=new ResourceSet(String.Join("\n",items.Select(x=>x.Spec)));
        if(result.Count!=items.Length)throw new ArgumentException();
        return result;
    }
    public override string ToString(){
        string provider=Type=="ssh"?"SSH":Type=="ali"?"阿里云":"腾讯云";
        return "  "+provider+"    "+Label+"    "+Profile+(Type=="ssh"?"":"    "+Region+"    "+Instance);
    }
}

internal sealed class ResourceEditor:Surface {
    static readonly string[] types={"ali","tencent","ssh"};
    readonly ComboBox kind;
    readonly TextBox label,profile,region,instance;
    readonly Label hint,profileName,error;
    readonly ResourceRow[] other;
    internal ResourceRow Selection{get;private set;}
    internal ResourceEditor(ResourceRow edit,IEnumerable<ResourceRow> existing):base(edit==null?"添加资源":"编辑资源",548,455){
        other=existing.Where(item=>item!=edit).ToArray();
        L("本次可查询的资源",26,13,450,35,14,true);
        L("只填本机已配置的名称，不要输入密码、密钥或令牌。",27,52,495,24,9.5f,false,sub);
        L("资源类型",27,89,114,29,9.5f,true);
        kind=Put(new ComboBox{DropDownStyle=ComboBoxStyle.DropDownList,AccessibleName="资源类型"},150,90,369,29);
        kind.Items.AddRange(new object[]{"阿里云 ECS","腾讯云 CVM","SSH 主机"});
        label=Field("显示名称",132,32);
        profileName=L("本机配置名",27,174,118,29,9.5f,true);
        profile=Input("本机配置名或 SSH 别名",174,64);
        region=Field("地域",216,64);
        instance=Field("实例 ID",258,80);
        hint=L("",27,294,492,47,9.3f,false,sub);
        error=L("",27,343,492,39,9.1f,true,rust);
        var cancel=B("取消",253,394,116,38,()=>Close());
        B(edit==null?"加入列表":"保存修改",383,394,136,38,Save,teal,System.Drawing.Color.White);
        CancelButton=cancel;
        if(edit!=null){
            label.Text=edit.Label;profile.Text=edit.Profile;region.Text=edit.Region;instance.Text=edit.Instance;
        }
        kind.SelectedIndexChanged+=(sender,args)=>RefreshKind();
        kind.SelectedIndex=edit==null?0:Array.IndexOf(types,edit.Type);
        ActiveControl=label;StartPosition=FormStartPosition.CenterParent;Finish();
    }
    TextBox Field(string title,int y,int max){
        L(title,27,y,118,29,9.5f,true);
        return Input(title,y,max);
    }
    TextBox Input(string title,int y,int max){
        return Put(new TextBox{MaxLength=max,AccessibleName=title,BorderStyle=BorderStyle.FixedSingle},150,y+2,369,28);
    }
    void RefreshKind(){
        error.Text="";
        bool ssh=kind.SelectedIndex==2;
        profileName.Text=ssh?"SSH 主机别名":"本机配置名";
        region.Enabled=instance.Enabled=!ssh;
        if(ssh){region.Clear();instance.Clear();}
        hint.Text=ssh?"使用 OpenSSH 中已配置并验证过的主机别名，例如 home-nas。只查询 uptime，地域和实例 ID 无需填写。":
            kind.SelectedIndex==0?"需已配置阿里云 CLI。例如 office、cn-hangzhou 和 i- 开头的实例 ID。显示名称会提供给 ChatGPT。":
            "需已配置腾讯云 CLI。例如 office、ap-shanghai 和 ins- 开头的实例 ID。显示名称会提供给 ChatGPT。";
    }
    void Save(){
        try{
            var row=new ResourceRow(types[kind.SelectedIndex],label.Text.Trim(),profile.Text.Trim(),region.Text.Trim(),instance.Text.Trim());
            ResourceRow.Selection(other.Concat(new[]{row}));
            Selection=row;DialogResult=DialogResult.OK;
        }catch(ArgumentException){
            error.Text="请核对必填项与重复项。配置名用英文、数字、点、下划线或短横线，开头用英文或数字。";
        }
    }
}
}
