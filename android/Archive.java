package cn.xny.fielddesk;
import java.util.zip.*;
import java.io.*;
import android.webkit.JavascriptInterface;
import android.util.Base64;

public final class Archive {
 private final Main app;
 private ZipOutputStream out;
 private File temp;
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
