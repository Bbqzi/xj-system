package cn.xny.fielddesk;
import java.io.*;
import java.net.*;
import java.security.*;
import java.security.cert.X509Certificate;
import java.security.cert.CertificateException;
import javax.net.ssl.*;
import org.json.JSONObject;
import com.google.zxing.*;
import com.google.zxing.common.HybridBinarizer;
import com.google.zxing.qrcode.QRCodeReader;

final class Link {
 static JSONObject decode(int w,int h,int[] pixels)throws Exception {
  LuminanceSource src=new RGBLuminanceSource(w,h,pixels);
  String raw=new QRCodeReader().decode(new BinaryBitmap(new HybridBinarizer(src)),
    java.util.Collections.singletonMap(DecodeHintType.TRY_HARDER,Boolean.TRUE)).getText();
  JSONObject q=new JSONObject(raw);
  validate(q);
  if(q.getInt("protocol")!=1 || !q.getString("secret").matches("[a-zA-Z0-9_-]{43}"))throw new IOException();
  return q;
 }
 static void validate(JSONObject q)throws Exception{
  String url=q.getString("endpoint");
  if(!url.matches("https://(10[.][0-9]{1,3}|192[.]168|172[.](1[6-9]|2[0-9]|3[01]))[.][0-9]{1,3}[.][0-9]{1,3}:38443")
    || !q.getString("pin").matches("[0-9a-f]{64}"))throw new IOException();
  for(String part:new URL(url).getHost().split("[.]"))
   if(Integer.parseInt(part)>255 || !part.equals(Integer.toString(Integer.parseInt(part))))throw new IOException();
 }
 static boolean matches(X509Certificate cert,String pin)throws Exception{
  cert.checkValidity();
  byte[] digest=MessageDigest.getInstance("SHA-256").digest(cert.getPublicKey().getEncoded());
  StringBuilder out=new StringBuilder();
  for(byte b:digest)out.append(String.format(java.util.Locale.ROOT,"%02x",b&255));
  return pin.equals(out.toString());
 }
 static class Status extends IOException { final int code;Status(int c){code=c;} }
 static JSONObject request(JSONObject q,String device)throws Exception{
  return exchange(q,device,null,null);
 }
 static JSONObject exchange(JSONObject q,String device,String kind,File zip)throws Exception{
  validate(q);
  boolean pair=device!=null;
  String pin=q.getString("pin");
  SSLContext ctx=SSLContext.getInstance("TLS");
  ctx.init(null,new TrustManager[]{new X509TrustManager(){
   public X509Certificate[] getAcceptedIssuers(){return new X509Certificate[0];}
   public void checkClientTrusted(X509Certificate[] c,String t)throws CertificateException{throw new CertificateException();}
   public void checkServerTrusted(X509Certificate[] c,String t)throws CertificateException{
    try{if(matches(c[0],pin))return;}catch(Exception e){throw new CertificateException(e);}
    throw new CertificateException();
   }
  }},null);
  URL url=new URL(q.getString("endpoint")+"/sync/v1/"+(kind==null?(pair?"pair":"session"):zip==null?"catalog":"upload/"+kind));
  HttpsURLConnection c=(HttpsURLConnection)url.openConnection(Proxy.NO_PROXY);
  try{
   c.setSSLSocketFactory(ctx.getSocketFactory());
   c.setHostnameVerifier((h,s)->{
    try{return url.getHost().equals(h)&&matches((X509Certificate)s.getPeerCertificates()[0],pin);}
    catch(Exception e){return false;}
   });
   c.setConnectTimeout(5000);c.setReadTimeout(kind==null?5000:90000);c.setInstanceFollowRedirects(false);
   c.setUseCaches(false);
   if(pair){
    byte[] b=new JSONObject().put("name",device).put("proof",q.getString("secret")).toString().getBytes("UTF-8");
    c.setRequestMethod("POST");c.setDoOutput(true);c.setFixedLengthStreamingMode(b.length);
    c.setRequestProperty("Content-Type","application/json");
    try(OutputStream o=c.getOutputStream()){o.write(b);}
   }else c.setRequestProperty("Authorization","Bearer "+q.getString("token"));
   if(zip!=null){
    c.setRequestMethod("POST");c.setDoOutput(true);c.setFixedLengthStreamingMode(zip.length());
    c.setRequestProperty("Content-Type","application/zip");
    try(InputStream input=new FileInputStream(zip);OutputStream dest=c.getOutputStream()){
     byte[] chunk=new byte[65536];int n;
     while((n=input.read(chunk))!=-1)dest.write(chunk,0,n);
    }
   }
   if(c.getResponseCode()!=200)throw new Status(c.getResponseCode());
   try(InputStream in=c.getInputStream()){
    ByteArrayOutputStream out=new ByteArrayOutputStream();
    byte[] b=new byte[512];int n;
    while((n=in.read(b))!=-1){if(out.size()+n>(kind==null?4096:16000000))throw new IOException();out.write(b,0,n);}
    JSONObject r=new JSONObject(out.toString("UTF-8"));
    if(kind!=null)return r;
    if(pair){
     if(!r.getString("compare").matches("[A-F0-9]{8}")||!r.getString("token").matches("[A-Za-z0-9_-]{43}"))throw new IOException();
     r.put("endpoint",q.getString("endpoint")).put("pin",pin);
    }else if(!r.getString("id").equals(q.getString("id")))throw new IOException();
    return r;
   }
  }finally{c.disconnect();}
 }
}
