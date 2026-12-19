package cn.xny.fielddesk;
import android.app.*;
import android.content.*;
import android.net.Uri;
import android.os.*;
import android.provider.MediaStore;
import android.view.*;
import android.webkit.*;
import android.widget.Toast;
import java.io.*;
import java.util.*;
import org.json.JSONObject;

public final class Main extends Activity {
 private static final int PICK=11,CAMERA=12,SAVE=13;
 private WebView web; PairUI pair;
 private ValueCallback<Uri[]> chooser;
 private Uri shot;
 private File pending;
 @Override public void onCreate(Bundle state){
  super.onCreate(state);
  File[] temps=getCacheDir().listFiles();
  if(temps!=null)for(File f:temps)if(f.getName().startsWith("shot-")||f.getName().startsWith("export-"))f.delete();
  web=new WebView(this);pair=new PairUI(this);web.addJavascriptInterface(pair,"Computer");
  setContentView(web);
  if(Build.VERSION.SDK_INT>=35){
   web.setOnApplyWindowInsetsListener((v,insets)->{
    android.graphics.Insets i=insets.getInsets(WindowInsets.Type.systemBars()|WindowInsets.Type.displayCutout()|WindowInsets.Type.ime());
    v.setPadding(i.left,i.top,i.right,i.bottom);return WindowInsets.CONSUMED;
   });
  }
  WebSettings s=web.getSettings();
  s.setJavaScriptEnabled(true);s.setDomStorageEnabled(true);
  s.setAllowFileAccess(false);s.setAllowContentAccess(false);s.setBlockNetworkLoads(true);
  web.setWebViewClient(new WebViewClient(){
   @Override public boolean shouldOverrideUrlLoading(WebView v,WebResourceRequest r){return true;}
  });
  web.setWebChromeClient(new WebChromeClient(){
   @Override public boolean onShowFileChooser(WebView v,ValueCallback<Uri[]> cb,FileChooserParams params){
    if(chooser!=null)chooser.onReceiveValue(null);chooser=cb;
    try{
     if(params.isCaptureEnabled()){
      String name="shot-"+UUID.randomUUID()+".jpg";
      shot=Uri.parse("content://cn.xny.fielddesk.photos/"+name);
      Intent intent=new Intent(MediaStore.ACTION_IMAGE_CAPTURE);
      intent.putExtra(MediaStore.EXTRA_OUTPUT,shot);
      intent.setClipData(ClipData.newRawUri("现场拍照",shot));
      intent.addFlags(Intent.FLAG_GRANT_WRITE_URI_PERMISSION|Intent.FLAG_GRANT_READ_URI_PERMISSION);
      startActivityForResult(intent,CAMERA);
     }else{
      boolean images=Arrays.toString(params.getAcceptTypes()).contains("image");
      Intent intent=new Intent(Intent.ACTION_OPEN_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE);
      intent.setType(images?"image/*":"*/*");
      intent.putExtra(Intent.EXTRA_ALLOW_MULTIPLE,images);
      startActivityForResult(intent,PICK);
     }
    }catch(Exception ex){chooser=null;cb.onReceiveValue(null);tip("设备没有可用的相机或文件选择器，请从相册选择");}
    return true;
   }
  });
  web.addJavascriptInterface(new Archive(this),"LocalZip");
  try(InputStream in=getAssets().open("index.html");ByteArrayOutputStream buf=new ByteArrayOutputStream()){
   byte[] part=new byte[8192];int n;
   while((n=in.read(part))!=-1)buf.write(part,0,n);
   web.loadDataWithBaseURL("https://appassets.androidplatform.net/",buf.toString("UTF-8"),"text/html","UTF-8",null);
  }catch(IOException ex){tip("无法打开内置页面，请重新安装");}
 }
 @Override protected void onDestroy(){if(pair!=null){pair.generation++;pair.handler.removeCallbacksAndMessages(null);}super.onDestroy();} void tip(String msg){Toast.makeText(this,msg,Toast.LENGTH_LONG).show();}
 @Override public void onBackPressed(){
  web.evaluateJavascript("typeof goBack==='function' && goBack()",r->{if(!"true".equals(r))moveTaskToBack(true);});
 }
 void save(File zip,String name){
  pending=zip;
  try{
   Intent intent=new Intent(Intent.ACTION_CREATE_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE);
   intent.setType("application/zip");intent.putExtra(Intent.EXTRA_TITLE,name);
   startActivityForResult(intent,SAVE);
  }catch(Exception e){complete("没有可用的文件保存程序");}
 }
 @Override protected void onActivityResult(int code,int result,Intent data){
  super.onActivityResult(code,result,data);if(code==71||code==72){pair.result(code,result,data);return;}
  if(code==SAVE){
   if(result!=RESULT_OK||data==null||data.getData()==null){complete("已取消保存，原记录仍保留");return;}
   Uri dest=data.getData();File z=pending;
   if(z==null)return;
   new Thread(()->{
    try{
     try(InputStream in=new FileInputStream(z);OutputStream out=getContentResolver().openOutputStream(dest,"wt")){
      if(out==null)throw new IOException();
      byte[] buf=new byte[65536];int n;
      while((n=in.read(buf))!=-1)out.write(buf,0,n);
     }
     complete("");
    }catch(Exception ex){complete("写入失败，请检查存储空间并重新导出");}
   }).start();return;
  }
  if(chooser==null)return;
  ArrayList<Uri> uris=new ArrayList<>();
  if(code==CAMERA&&shot!=null){
   revokeUriPermission(shot,Intent.FLAG_GRANT_WRITE_URI_PERMISSION|Intent.FLAG_GRANT_READ_URI_PERMISSION);
   if(result==RESULT_OK&&new File(getCacheDir(),shot.getLastPathSegment()).length()>0)uris.add(shot);
   else if(result==RESULT_OK)tip("未收到照片，请重拍或从相册选择");
   shot=null;
  }else if(code==PICK&&result==RESULT_OK&&data!=null){
   if(data.getClipData()!=null){
    ClipData clip=data.getClipData();
    for(int i=0;i<clip.getItemCount();i++)uris.add(clip.getItemAt(i).getUri());
   }else if(data.getData()!=null)uris.add(data.getData());
   uris.removeIf(u->u==null||!"content".equals(u.getScheme())||"cn.xny.fielddesk.photos".equals(u.getAuthority()));
  }
  ValueCallback<Uri[]> cb=chooser;chooser=null;
  cb.onReceiveValue(uris.isEmpty()?null:uris.toArray(new Uri[0]));
 }
 void complete(String error){
  runOnUiThread(()->{
   if(pending!=null)pending.delete();pending=null;
   if(!isDestroyed())web.evaluateJavascript("finishArchive("+JSONObject.quote(error)+")",null);
  });
 }
}
