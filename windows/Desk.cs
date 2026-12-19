using System;
using System.IO;
using System.Text;
using System.Diagnostics;
using System.Threading;
using System.Threading.Tasks;
using System.Drawing;
using System.Windows.Forms;
using Microsoft.Win32;
using Microsoft.Web.WebView2.WinForms;
using Microsoft.Web.WebView2.Core;
using System.Reflection;
[assembly:AssemblyVersion("2.2.0.0")]
[assembly:AssemblyProduct("新能源检查工作台")]
[assembly:AssemblyTitle("新能源检查工作台")]
class Desk:Form {
 const string NameCN="新能源检查工作台";
 const string RunKey=@"Software\Microsoft\Windows\CurrentVersion\Run";
 static string dir=AppDomain.CurrentDomain.BaseDirectory;
 static bool lab=File.Exists(Path.Combine(dir,"lab.flag"));
 static string home=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),lab?"EnergyDesk-QA-703":NameCN);
 static string url;
 static bool test,background;
 static EventWaitHandle wake;
 WebView2 web=new WebView2();
 NotifyIcon tray=new NotifyIcon();
 Label banner=new Label();
 Process proc;
 string session;
 bool owned,leaving,ready;
 [STAThread] static int Main(string[] args){
  Application.EnableVisualStyles();Application.SetCompatibleTextRenderingDefault(false);
  if(Array.IndexOf(args,"--runtime")>=0){try{return String.IsNullOrEmpty(CoreWebView2Environment.GetAvailableBrowserVersionString())?1:0;}catch{return 1;}}
  test=Array.IndexOf(args,"--check")>=0;
  background=test||Array.IndexOf(args,"--tray")>=0;
  Directory.CreateDirectory(home);
  int port;
  if(!int.TryParse(Environment.GetEnvironmentVariable("INSPECT_PORT"),out port))port=3000;
  if(lab)port=38781;
  url="http://127.0.0.1:"+port+"/";
  string key=lab?"EnergyDeskTest703":"EnergyDeskWindows2";
  bool first;
  using(var gate=new Mutex(true,"Local\\"+key,out first)){
   wake=new EventWaitHandle(false,EventResetMode.AutoReset,"Local\\"+key+"Show");
   if(!first){if(!background)wake.Set();return 0;}
   try{Application.Run(new Desk());}catch(Exception e){File.AppendAllText(Path.Combine(home,"startup.log"),e.ToString());return 2;}
  }
  return Environment.ExitCode;
 }
 Desk(){
  Text=NameCN;Icon=Icon.ExtractAssociatedIcon(Application.ExecutablePath);
  MinimumSize=new Size(800,560);Size=new Size(1280,840);StartPosition=FormStartPosition.CenterScreen;
  WindowState=FormWindowState.Maximized;
  if(background){Opacity=0;ShowInTaskbar=false;}
  web.Dock=DockStyle.Fill;Controls.Add(web);
  banner.Dock=DockStyle.Fill;banner.TextAlign=ContentAlignment.MiddleCenter;
  banner.Font=new Font("Microsoft YaHei UI",14);banner.Text="正在启动新能源检查工作台…";
  banner.BackColor=Color.White;banner.ForeColor=Color.FromArgb(16,86,106);Controls.Add(banner);banner.BringToFront();
  var menu=new ContextMenuStrip();
  menu.Items.Add("打开工作台",null,(s,e)=>Reveal());
  menu.Items.Add("在浏览器中打开",null,(s,e)=>{if(ready)Process.Start(url);});
  menu.Items.Add("打开数据目录",null,(s,e)=>Process.Start(home));
  var auto=new ToolStripMenuItem("登录 Windows 后自动启动");
  using(var k=Registry.CurrentUser.OpenSubKey(RunKey))auto.Checked=k!=null&&k.GetValue("EnergyDesk")!=null;
  auto.Enabled=!lab;
  auto.Click+=(s,e)=>{
   try{using(var k=Registry.CurrentUser.CreateSubKey(RunKey)){
    if(auto.Checked)k.DeleteValue("EnergyDesk",false);
    else k.SetValue("EnergyDesk","\""+Application.ExecutablePath+"\" --tray");
    auto.Checked=!auto.Checked;
   }}catch(Exception ex){MessageBox.Show(ex.Message);}
  };
  menu.Items.Add(auto);
  menu.Items.Add("退出桌面端",null,(s,e)=>{Reveal();ConfirmExit();});
  tray.Icon=Icon;tray.Text=Text;tray.ContextMenuStrip=menu;tray.Visible=!test;tray.DoubleClick+=(s,e)=>Reveal();
  var timer=new System.Windows.Forms.Timer{Interval=400};
  timer.Tick+=(s,e)=>{if(wake.WaitOne(0))Reveal();};timer.Start();
  FormClosed+=(s,e)=>{timer.Stop();tray.Dispose();web.Dispose();};
  FormClosing+=(s,e)=>{
   if(leaving)return;
   if(e.CloseReason==CloseReason.WindowsShutDown){StopSignal();return;}
   e.Cancel=true;
   var result=MessageBox.Show(this,"是：隐藏到系统托盘，继续运行。\n否：退出桌面端。\n取消：返回检查。",Text,MessageBoxButtons.YesNoCancel,MessageBoxIcon.Question);
   if(result==DialogResult.Yes)Hide();else if(result==DialogResult.No)ConfirmExit();
  };
  Shown+=async(s,e)=>await StartDesk();
 }
 void Reveal(){Opacity=1;ShowInTaskbar=true;Show();WindowState=FormWindowState.Maximized;Activate();}
 async void ConfirmExit(){
  if(leaving)return;
  if(MessageBox.Show(this,owned?"退出将停止本窗口启动的服务，网页版将暂时断开。请先保存操作。":"退出后已存在的网页版服务继续运行。请先保存操作。",Text,MessageBoxButtons.OKCancel)!=DialogResult.OK)return;
  await Finish();
 }
 void StopSignal(){
  if(session!=null&&proc!=null&&!proc.HasExited)File.WriteAllText(Path.Combine(session,"stop"),"stop");
 }
 async Task Finish(){
  if(leaving)return;
  leaving=true;
  if(ready)try{await web.ExecuteScriptAsync("if(typeof draftSession!=='undefined')draftSession?.save();");await Task.Delay(550);}catch{}
  StopSignal();
  if(proc!=null&&!proc.HasExited){
   for(int i=0;i<300&&!proc.HasExited;i++)await Task.Delay(100);
   if(!proc.HasExited&&!test){leaving=false;MessageBox.Show("正在等待后台写入完成，请稍后再退出。");return;}
  }
  Close();
 }
 async Task StartDesk(){
  string log=Path.Combine(home,"check.txt");
  try{
   if(test)File.WriteAllText(log,"starting");
   string token=Guid.NewGuid().ToString("N");
   session=Path.Combine(home,"sessions",token);Directory.CreateDirectory(session);
   var pi=new ProcessStartInfo(Path.Combine(dir,@"runtime\pythonw.exe"),"-B -X utf8 desktop_host.py "+token);
   pi.WorkingDirectory=dir;pi.UseShellExecute=false;pi.CreateNoWindow=true;
   pi.EnvironmentVariables["ENERGY_DESK_HOME"]=home;
   if(lab){pi.EnvironmentVariables["INSPECT_PORT"]="38781";pi.EnvironmentVariables["INSPECT_BACKUP"]="";pi.EnvironmentVariables.Remove("INSPECT_BACKUP");pi.EnvironmentVariables.Remove("INSPECT_KEY");pi.EnvironmentVariables.Remove("INSPECT_WEBHOOK");}
   proc=Process.Start(pi);
   string file=Path.Combine(session,"state");
   for(int i=0;i<600&&!File.Exists(file)&&!proc.HasExited;i++)await Task.Delay(100);
   if(!File.Exists(file))throw new Exception("后台启动失败，请查看数据目录中的 desktop.log。");
   string status=File.ReadAllText(file);owned=status=="owned";
   if(!owned&&status!="shared")throw new Exception(status);
   var env=await CoreWebView2Environment.CreateAsync(null,Path.Combine(home,"WebView2"));
   await web.EnsureCoreWebView2Async(env);
   var view=web.CoreWebView2;
   view.Settings.AreDevToolsEnabled=lab;
   view.NewWindowRequested+=(s,e)=>{e.Handled=true;if(e.Uri.StartsWith(url))Process.Start(e.Uri);};
   view.NavigationStarting+=(s,e)=>{if(!e.Uri.StartsWith(url)&&!e.Uri.StartsWith("blob:"+url))e.Cancel=true;};
   var loaded=new TaskCompletionSource<bool>();
   view.NavigationCompleted+=(s,e)=>loaded.TrySetResult(e.IsSuccess);
   view.Navigate(url+"#home");
   if(await Task.WhenAny(loaded.Task,Task.Delay(30000))!=loaded.Task||!loaded.Task.Result)throw new Exception("工作台页面加载失败。");
   ready=true;banner.Visible=false;
   tray.Text=NameCN+(owned?" · 本机服务运行中":" · 已连接网页版");
   if(background&&!test)Hide();
   if(test){
    string result="";
    foreach(string page in new[]{"home","projects","plans","issues","photos","reports"}){
     await web.ExecuteScriptAsync("location.hash='"+page+"'");
     bool ok=false;
     for(int i=0;i<80;i++){
      await Task.Delay(150);
      if(await web.ExecuteScriptAsync("!!(document.querySelector('.brand')&&document.querySelector('#main .panel')&&typeof D!=='undefined'&&D&&currentPage()==='"+page+"')")=="true"){ok=true;break;}
     }
     if(!ok)throw new Exception("界面验证失败 "+page+" "+await web.ExecuteScriptAsync("document.body.innerText.slice(0,100)"));
     result+=" "+page;
    }
    if(lab){
     await web.ExecuteScriptAsync(@"window.qaDone='';(async()=>{
       if(!D.projects.length){
        const id=(await request('/projects',[{name:'隔离验收项目',type:'储能',target:4,year:D.today.slice(0,4)}])).added_ids[0];
        await request('/plans',{title:'验收',date:D.today,inspector:'测试人员',projects:[id]});
        await refresh();
        const form=new FormData();
        form.append('details',JSON.stringify({checked:D.today,inspector:'测试人员',issues:[{text:'甲，乙。',due:D.today,count:1},{text:'第二条',due:D.today,count:0}]}));
        form.append('files',await (await fetch('/static/demo/park.jpg')).blob(),'park.jpg');
        await request('/visits/'+D.visits[0].id+'/inspect',form);
        await refresh();
       }
       const cat=await request('/field');
       const pic=await fetch('/api/work/photos/'+D.photos[0].id);
       const bk=await fetch('/api/work/export/backup');
       if(!pic.ok||!bk.ok||(await bk.blob()).size<1000||cat.projects[0].completed[D.today.slice(0,4)]!==1||D.issues.length!==2)throw Error('数据异常');
       window.qaDone='ok';
     })().catch(e=>window.qaDone=e.message);");
     string q="";
     for(int i=0;i<150;i++){await Task.Delay(200);q=await web.ExecuteScriptAsync("window.qaDone");if(q.Length>2)break;}
     if(q!="\"ok\"")throw new Exception("隔离数据测试失败 "+q);
     result+=" checked-photo-backup";
    }
    File.WriteAllText(log,"PASS "+status+result+" "+await web.ExecuteScriptAsync("[D.projects.length,D.visits.length,D.issues.length,D.photos.length]"));
    await Finish();
   }
  }catch(Exception ex){
   File.WriteAllText(log,ex.ToString());Environment.ExitCode=1;
   if(!test)MessageBox.Show(ex.Message,NameCN,MessageBoxButtons.OK,MessageBoxIcon.Error);
   BeginInvoke(new Action(async ()=>await Finish()));
  }
 }
}

