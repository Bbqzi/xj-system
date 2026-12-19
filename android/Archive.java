package cn.xny.fielddesk;
import java.util.zip.*;
import java.io.*;
import android.webkit.JavascriptInterface;
import android.util.Base64;

public final class Archive {
 private final Main app;
 private ZipOutputStream out;
 private File temp;
 private volatile String reply;
 private boolean busy;
 @JavascriptInterface public synchronized boolean sync(String kind){
  if(busy||!("catalog".equals(kind)||"checks".equals(kind)||"feedback".equals(kind)||"project".equals(kind)))return false;
  try{
   if(!kind.equals("catalog")){out.close();out=null;}
   File zip=kind.equals("catalog")?null:temp;
   if(zip!=null)temp=null;
   busy=true;reply=null;
   new Thread(()->{
    String value;
    try{
     org.json.JSONObject auth=app.pair.credential(null);
     value=Link.exchange(auth,null,kind,zip).toString();
    }catch(Link.Status e){value="!"+e.code;}
    catch(javax.net.ssl.SSLException e){value="!tls";}
    catch(IOException e){value="!network";}
    catch(Exception e){value="!pair";}
    finally{if(zip!=null)zip.delete();}
    synchronized(this){reply=value;busy=false;}
   }).start();
   return true;
  }catch(Exception e){abort();return false;}
 }
 @JavascriptInterface public synchronized String result(int offset){
  if(reply==null)return "";
  if(offset<0||offset>reply.length())return "!error";
  int end=Math.min(offset+32000,reply.length());
  if(end<reply.length()&&Character.isHighSurrogate(reply.charAt(end-1)))end--;
  String chunk=(end==reply.length()?"=":"+")+reply.substring(offset,end);
  if(end==reply.length())reply=null;
  return chunk;
 }
 Archive(Main m){app=m;}
 @JavascriptInterface public synchronized boolean begin(){
  abort();
  try{
   temp=File.createTempFile("export-",".zip",app.getCacheDir());
   out=new ZipOutputStream(new BufferedOutputStream(new FileOutputStream(temp)));
   out.setLevel(0);return true;
  }catch(Exception ex){abort();return false;}
 }
 @JavascriptInterface public synchronized boolean entry(String name){
  if(!name.matches("attachments/[a-f0-9-]{36}|(manifest|inspections|issues|projects)[.]json"))return false;
  try{out.putNextEntry(new ZipEntry(name));return true;}catch(Exception ex){return false;}
 }
 @JavascriptInterface public synchronized boolean chunk(String data){
  try{out.write(Base64.decode(data,Base64.NO_WRAP));return true;}catch(Exception ex){return false;}
 }
 @JavascriptInterface public synchronized void abort(){
  try{if(out!=null)out.close();}catch(Exception ignored){}
  if(temp!=null)temp.delete();temp=null;out=null;
 }
 @JavascriptInterface public synchronized boolean finish(String name){
  try{out.close();out=null;File z=temp;temp=null;app.runOnUiThread(()->app.save(z,name));return true;}
  catch(Exception ex){abort();return false;}
 }
}
