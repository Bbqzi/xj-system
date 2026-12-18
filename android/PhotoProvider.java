package cn.xny.fielddesk;
import android.content.*;
import android.database.*;
import android.net.Uri;
import android.os.ParcelFileDescriptor;
import android.provider.OpenableColumns;
import java.io.*;

public final class PhotoProvider extends ContentProvider {
 public boolean onCreate(){return true;}
 public String getType(Uri uri){return "image/jpeg";}
 private File resolve(Uri uri){
  String name=uri.getLastPathSegment();
  if(name==null||!name.matches("shot-[a-f0-9-]{36}[.]jpg"))throw new SecurityException();
  return new File(getContext().getCacheDir(),name);
 }
 public ParcelFileDescriptor openFile(Uri u,String mode) throws FileNotFoundException{
  return ParcelFileDescriptor.open(resolve(u),ParcelFileDescriptor.parseMode(mode));
 }
 public Cursor query(Uri uri,String[] cols,String sel,String[] args,String order){
  File f=resolve(uri);
  if(cols==null)cols=new String[]{OpenableColumns.DISPLAY_NAME,OpenableColumns.SIZE};
  MatrixCursor m=new MatrixCursor(cols);MatrixCursor.RowBuilder r=m.newRow();
  for(String col:cols)r.add(OpenableColumns.DISPLAY_NAME.equals(col)?f.getName():OpenableColumns.SIZE.equals(col)?Long.valueOf(f.length()):null);
  return m;
 }
 public Uri insert(Uri u,ContentValues v){throw new UnsupportedOperationException();}
 public int delete(Uri u,String s,String[] a){return 0;}
 public int update(Uri u,ContentValues v,String s,String[] a){return 0;}
}
