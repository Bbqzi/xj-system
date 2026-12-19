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
  scan.setText("实时扫码");album.setText("从相册识别");forget.setText("断开并忘记电脑");
  scan.setOnClickListener(v->scan());album.setOnClickListener(v->pick(false));
  forget.setOnClickListener(v->new AlertDialog.Builder(a).setMessage("删除本机连接凭据？请同时在电脑撤销授权。检查记录不会删除。")
    .setPositiveButton("忘记",(d,i)->{synchronized(this){generation++;prefs.edit().clear().apply();label("未连接 · 扫码");}idle();}).setNegativeButton("取消",null).show());
  box.addView(scan);box.addView(album);box.addView(forget);
  ScrollView scroll=new ScrollView(a);scroll.addView(box);
  dialog=new AlertDialog.Builder(a).setTitle("连接电脑").setView(scroll).setNegativeButton("关闭",null).create();
  dialog.setOnDismissListener(d->{generation++;dialog=null;handler.removeCallbacksAndMessages(null);tick();});
  dialog.show();idle();
  if(prefs.contains("link")){state.setText("正在验证已保存的电脑…");run(++generation,null,null);}
 }

 boolean active,busy;
 Dialog preview;
 final Handler timer=new Handler(Looper.getMainLooper());
 void tick(){
  timer.removeCallbacksAndMessages(null);
  if(!active||a.isDestroyed())return;
  timer.postDelayed(this::tick,4000);
  if(busy)return;
  if(!prefs.contains("link")){label("未连接 · 扫码");return;}
  busy=true;int g=generation;
  new Thread(()->{
   try{JSONObject r=Link.request(credential(null),null);String name=r.optString("name");
    timer.post(()->{if(g==generation)label("已连接 · "+name);});}
   catch(Exception e){timer.post(()->{if(g==generation)label("连接中断 · 重试");});}
   finally{timer.post(()->busy=false);}
  }).start();
 }
 void label(String msg){if(active&&!a.isDestroyed())a.web.evaluateJavascript("if(typeof connection==='function'&&!exchanging)connection("+JSONObject.quote(msg)+")",null);}
 void scan(){
  if(dialog==null)return;
  if(a.checkSelfPermission("android.permission.CAMERA")!=0){a.requestPermissions(new String[]{"android.permission.CAMERA"},89);return;}
  int g=++generation;state.setText("正在识别二维码…");
  android.view.SurfaceView surface=new android.view.SurfaceView(a);
  FrameLayout frame=new FrameLayout(a);frame.addView(surface);
  android.view.View mask=new android.view.View(a){
   protected void onDraw(Canvas c){
    int w=getWidth(),h=getHeight(),s=Math.min(w,h)*4/5,x=(w-s)/2,y=(h-s)/2;
    Paint p=new Paint();p.setColor(0x88000000);c.drawRect(0,0,w,y,p);c.drawRect(0,y+s,w,h,p);c.drawRect(0,y,x,y+s,p);c.drawRect(x+s,y,w,y+s,p);
    p.setColor(0xff53f6c1);p.setStrokeWidth(8);
    for(int i:new int[]{-1,1})for(int j:new int[]{-1,1}){
     int u=(w+i*s)/2,v=(h+j*s)/2;c.drawLine(u,v,u-i*s/9,v,p);c.drawLine(u,v,u,v-j*s/9,p);
    }
   }
  };frame.addView(mask);
  AlertDialog win=new AlertDialog.Builder(a).setTitle("请将电脑二维码放入框内，自动识别").setView(frame).setNegativeButton("返回",null).setNeutralButton("相册",(d,i)->pick(false)).setPositiveButton("手电筒",null).create();
  preview=win;
  surface.getHolder().addCallback(new android.view.SurfaceHolder.Callback(){
   android.hardware.Camera cam;
   public void surfaceChanged(android.view.SurfaceHolder h,int f,int w,int t){}
   public void surfaceDestroyed(android.view.SurfaceHolder h){close();}
   void close(){if(cam!=null){cam.release();cam=null;}}
   public void surfaceCreated(android.view.SurfaceHolder h){
    try{
     cam=android.hardware.Camera.open();
     win.getButton(-1).setOnClickListener(v->{try{
      android.hardware.Camera.Parameters f=cam.getParameters();f.setFlashMode("torch".equals(f.getFlashMode())?"off":"torch");cam.setParameters(f);
     }catch(Exception e){a.tip("此设备不支持手电筒");}});
     android.hardware.Camera.Parameters p=cam.getParameters();
     if(p.getSupportedFocusModes().contains("continuous-picture"))p.setFocusMode("continuous-picture");
     p.setPreviewFormat(17);cam.setParameters(p);cam.setDisplayOrientation(a.getResources().getConfiguration().orientation==1?90:0);
     cam.setPreviewDisplay(h);cam.startPreview();next();
    }catch(Exception e){win.dismiss();state.setText("无法打开相机，请检查权限或从相册识别");}
   }
   void next(){if(cam!=null&&win.isShowing())cam.setOneShotPreviewCallback((data,c)->{
    android.hardware.Camera.Size size=c.getParameters().getPreviewSize();
    new Thread(()->{
     try{
      int vw=surface.getWidth(),vh=surface.getHeight(),side=Math.min(vw,vh)*4/5;
      boolean portrait=a.getResources().getConfiguration().orientation==1;
      int w=size.width*side/(portrait?vh:vw),h=size.height*side/(portrait?vw:vh),n=Math.min(w,h);
      int[] pixels=new int[n*n];
      for(int y=0;y<n;y++)for(int x=0;x<n;x++)pixels[y*n+x]=(data[((size.height-h)/2+y*h/n)*size.width+(size.width-w)/2+x*w/n]&255)*65793;
      w=h=n;
      JSONObject q=Link.decode(w,h,pixels);
      post(g,()->{if(!win.isShowing())return;surface.performHapticFeedback(0);win.dismiss();state.setText("正在识别二维码…");
      post(g,()->new AlertDialog.Builder(a).setTitle("确认配对").setMessage("请确认二维码来自自己的电脑\n"+q.optString("endpoint")+"\n授权成功后替换本机旧连接。")
      .setPositiveButton("申请连接",(d,i)->{if(g==generation){label("正在连接…");state.setText("正在连接…");run(g,q,null);}})
      .setNegativeButton("取消",null).setOnDismissListener(d->{if(g==generation&&state.getText().toString().startsWith("正在识别"))idle();}).show());
   
      });
     }catch(Exception e){handler.postDelayed(this::next,140);}
    }).start();
   });}
   {win.setOnDismissListener(d->{close();preview=null;if(g==generation&&state.getText().toString().startsWith("正在识别"))idle();});}
  });
  win.show();win.getWindow().setLayout(-1,(int)(a.getResources().getDisplayMetrics().heightPixels*.78));
 }
 void idle(){state.setText("手机和电脑接入同一局域网。在电脑「手机设备连接」开启服务并刷新配对码。对准完整二维码，核对双方显示的数字和字母后在电脑授权。");}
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
   }else a.startActivityForResult(new Intent(Build.VERSION.SDK_INT>=33?"android.provider.action.PICK_IMAGES":Intent.ACTION_GET_CONTENT).setType("image/*"),72);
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
      .setPositiveButton("申请连接",(d,i)->{if(g==generation){label("正在连接…");state.setText("正在连接…");run(g,q,null);}})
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
    post(g,()->{state.setText("已连接 · "+result.optString("name")+"\n"+auth.optString("endpoint")+"\n已通过授权，请在电脑开启同步，再返回「我的」下载或上传。");later(g,null,4000);});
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


