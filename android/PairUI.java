package cn.xny.fielddesk;
import android.app.*;
import android.content.*;
import android.graphics.*;
import android.net.Uri;
import android.os.*;
import android.provider.MediaStore;
import android.security.keystore.*;
import android.widget.*;
import java.io.*;
import java.security.*;
import java.util.*;
import javax.crypto.*;
import javax.crypto.spec.GCMParameterSpec;
import org.json.JSONObject;

final class PairUI {
 final Main a;
 final Handler handler=new Handler(Looper.getMainLooper());
 final SharedPreferences prefs;
 AlertDialog dialog;
 TextView state;
 File photo;
 volatile int generation;
 PairUI(Main owner){a=owner;prefs=a.getSharedPreferences("computer",0);}
 @android.webkit.JavascriptInterface public void open(){a.runOnUiThread(()->show());}
 void show(){
  if(a.isFinishing()||a.isDestroyed()||dialog!=null)return;
  LinearLayout box=new LinearLayout(a);box.setOrientation(LinearLayout.VERTICAL);
  int p=(int)(24*a.getResources().getDisplayMetrics().density);box.setPadding(p,p/2,p,0);
  state=new TextView(a);state.setTextSize(16);box.addView(state);
  Button scan=new Button(a),album=new Button(a),forget=new Button(a);
  scan.setText("拍照扫码");album.setText("从相册识别");forget.setText("忘记电脑");
  scan.setOnClickListener(v->pick(true));album.setOnClickListener(v->pick(false));
  forget.setOnClickListener(v->new AlertDialog.Builder(a).setMessage("删除本机连接凭据？请同时在电脑撤销授权。检查记录不会删除。")
    .setPositiveButton("忘记",(d,i)->{synchronized(this){generation++;prefs.edit().clear().apply();}idle();}).setNegativeButton("取消",null).show());
  box.addView(scan);box.addView(album);box.addView(forget);
  ScrollView scroll=new ScrollView(a);scroll.addView(box);
  dialog=new AlertDialog.Builder(a).setTitle("连接电脑").setView(scroll).setNegativeButton("关闭",null).create();
  dialog.setOnDismissListener(d->{generation++;dialog=null;handler.removeCallbacksAndMessages(null);});
  dialog.show();idle();
  if(prefs.contains("link")){state.setText("正在验证已保存的电脑…");run(++generation,null,null);}
 }
 void idle(){state.setText("手机和电脑接入同一局域网。在电脑「手机设备连接」开启服务并刷新配对码。拍摄完整二维码，核对双方显示的数字和字母后在电脑授权。");}
 void pick(boolean camera){
  try{
   if(camera){
    String file="shot-"+UUID.randomUUID()+".jpg";
    photo=new File(a.getCacheDir(),file);
    Uri uri=Uri.parse("content://cn.xny.fielddesk.photos/"+file);
    Intent i=new Intent(MediaStore.ACTION_IMAGE_CAPTURE).putExtra(MediaStore.EXTRA_OUTPUT,uri);
    i.setClipData(ClipData.newRawUri("二维码",uri));
    i.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION|Intent.FLAG_GRANT_WRITE_URI_PERMISSION);
    a.startActivityForResult(i,71);
   }else a.startActivityForResult(new Intent(Intent.ACTION_OPEN_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE).setType("image/*"),72);
  }catch(Exception e){a.tip("无法打开相机或相册，请换一种方式");}
 }
 void result(int code,int result,Intent data){
  if(dialog==null)show();
  File f=code==71?photo:null;photo=null;
  if(result!=Activity.RESULT_OK){if(f!=null)f.delete();return;}
  Uri uri=f!=null?Uri.fromFile(f):data==null?null:data.getData();
  if(uri==null||(f==null&&!"content".equals(uri.getScheme()))){a.tip("请重新扫码");return;}
  int g=++generation;state.setText("正在识别二维码…");
  new Thread(()->{
   try{
    BitmapFactory.Options opt=new BitmapFactory.Options();opt.inJustDecodeBounds=true;
    try(InputStream in=a.getContentResolver().openInputStream(uri)){BitmapFactory.decodeStream(in,null,opt);}
    opt.inJustDecodeBounds=false;opt.inSampleSize=1;
    while(Math.max(opt.outHeight,opt.outWidth)/opt.inSampleSize>2048)opt.inSampleSize*=2;
    Bitmap b;
    try(InputStream in=a.getContentResolver().openInputStream(uri)){b=BitmapFactory.decodeStream(in,null,opt);}
    int w=b.getWidth(),h=b.getHeight();int[] rgb=new int[w*h];b.getPixels(rgb,0,w,0,0,w,h);b.recycle();
    JSONObject q=Link.decode(w,h,rgb);
    post(g,()->new AlertDialog.Builder(a).setTitle("确认配对").setMessage("请确认二维码来自自己的电脑\n"+q.optString("endpoint")+"\n授权成功后替换本机旧连接。")
      .setPositiveButton("申请连接",(d,i)->{if(g==generation){state.setText("正在连接…");run(g,q,null);}})
      .setNegativeButton("取消",null).setOnDismissListener(d->{if(g==generation&&state.getText().toString().startsWith("正在识别"))idle();}).show());
   }catch(Exception e){post(g,()->state.setText("无法识别工作台二维码。请让二维码占据画面中央，保留完整白边后重试。"));}
   finally{if(f!=null)f.delete();}
  }).start();
 }
 void post(int g,Runnable r){handler.post(()->{if(g==generation&&dialog!=null&&!a.isDestroyed())r.run();});}
 synchronized JSONObject credential(JSONObject save)throws Exception{
  KeyStore ks=KeyStore.getInstance("AndroidKeyStore");ks.load(null);
  String alias="fielddesk.pair.v1";
  if(!ks.containsAlias(alias)){
   KeyGenerator gen=KeyGenerator.getInstance("AES","AndroidKeyStore");
   gen.init(new KeyGenParameterSpec.Builder(alias,KeyProperties.PURPOSE_ENCRYPT|KeyProperties.PURPOSE_DECRYPT)
    .setBlockModes("GCM").setEncryptionPaddings("NoPadding").build());gen.generateKey();
  }
  Key k=ks.getKey(alias,null);Cipher c=Cipher.getInstance("AES/GCM/NoPadding");
  if(save!=null){
   c.init(Cipher.ENCRYPT_MODE,k);
   String encoded=Base64.getEncoder().encodeToString(c.getIV())+"."+Base64.getEncoder().encodeToString(c.doFinal(save.toString().getBytes("UTF-8")));
   if(!prefs.edit().putString("link",encoded).commit())throw new IOException();
   return save;
  }
  String[] parts=prefs.getString("link","").split("[.]");
  c.init(Cipher.DECRYPT_MODE,k,new GCMParameterSpec(128,Base64.getDecoder().decode(parts[0])));
  return new JSONObject(new String(c.doFinal(Base64.getDecoder().decode(parts[1])),"UTF-8"));
 }
 void run(int g,JSONObject qr,JSONObject pending){
  if(g!=generation)return;
  new Thread(()->{
   try{
    if(qr!=null){
     JSONObject auth=Link.request(qr,Build.MODEL);
     post(g,()->{state.setText("等待电脑授权，核对码\n"+auth.optString("compare")+"\n一致后请在电脑点击允许。");later(g,auth,1800);});
     return;
    }
    JSONObject auth=pending==null?credential(null):pending;
    JSONObject result=Link.request(auth,null);
    if("pending".equals(result.getString("status"))){post(g,()->later(g,auth,2000));return;}
    if(!"connected".equals(result.getString("status")))throw new IOException();
    if(pending!=null)synchronized(this){if(g!=generation)return;credential(auth);}
    post(g,()->{state.setText("已连接 · "+result.optString("name")+"\n"+auth.optString("endpoint")+"\n已通过授权，请在电脑开启同步，再返回「我的」下载或上传。");later(g,null,20000);});
   }catch(Exception e){
    String msg=e instanceof Link.Status?(((Link.Status)e).code==401?"授权已过期、被拒绝或撤销，请重新扫码。":"配对码无效或已使用，请在电脑刷新后重试。"):
     e instanceof javax.net.ssl.SSLException?"证书验证失败，请检查时间并重新扫码。":
     !(e instanceof IOException)?"凭据不可用，请重新扫码。":"连接失败，请检查同一局域网、电脑服务和防火墙。";
    post(g,()->{state.setText(msg);if(qr==null&&e instanceof IOException&&!(e instanceof Link.Status)&&!(e instanceof javax.net.ssl.SSLException))later(g,pending,10000);});
   }
  }).start();
 }
 void later(int g,JSONObject auth,int ms){handler.postDelayed(()->run(g,null,auth),ms);}
}
