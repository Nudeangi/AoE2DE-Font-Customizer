// Adapted from AOE2DE-FontGenerator 1.1.0, FontGenerator.cs.
// Copyright (c) 2020 Sakura Iris. MIT license: licenses/FontGenerator-MIT.txt.
// Changes: standalone WPF renderer, per-page streaming, direct BGRA DDS output,
// safe packing, finite empty glyph metadata, independent output directory.
// v1.0.2: match the supplied upstream PNG/DDS RGB transfer; no geometry changes.
using System;
using System.IO;
using System.Linq;
using System.Collections.Generic;
using System.Windows;
using System.Windows.Media;
using System.Windows.Media.Imaging;

public static class AtlasGenerator {
    private sealed class Glyph {
        public ushort Code; public int Page;
        public float W,H,U,S,V,T,X0,Y0,Advance;
    }
    private sealed class Sheet {
        public DrawingVisual Visual; public DrawingContext Context;
        public Sheet(int size) {
            Visual = new DrawingVisual(); Context = Visual.RenderOpen();
            Context.DrawRectangle(Brushes.Black,null,new Rect(0,0,size,size));
        }
    }
    private static byte[] LinearRgbTable() {
        var table = new byte[256];
        for (int i=0; i<256; i++) {
            double s=i/255.0;
            double linear=s<=0.04045 ? s/12.92 : Math.Pow((s+0.055)/1.055,2.4);
            table[i]=(byte)Math.Round(linear*255.0,MidpointRounding.ToEven);
        }
        return table;
    }
    private static void SavePage(Sheet sheet, int size, int page, string dir) {
        sheet.Context.Close();
        var bmp = new RenderTargetBitmap(size,size,96,96,PixelFormats.Pbgra32);
        bmp.Render(sheet.Visual);
        byte[] pixels = new byte[checked(size*size*4)];
        bmp.CopyPixels(pixels,size*4,0);
        // Opaque black background makes premultiplied BGRA identical to straight BGRA.
        // Match the upstream sample's PNG -> linear RGB DDS transfer. Leave alpha unchanged.
        byte[] linear = LinearRgbTable();
        for (int i=0; i<pixels.Length; i+=4) {
            pixels[i]=linear[pixels[i]];
            pixels[i+1]=linear[pixels[i+1]];
            pixels[i+2]=linear[pixels[i+2]];
        }
        // Legacy DDS header matching the 1.1.0 generated sample, one mip level.
        uint[] header = {0x20534444,124,0x2100f,(uint)size,(uint)size,(uint)(size*4),1,1,
            0,0,0,0,0,0,0,0,0,0,0,32,65,0,32,0x00ff0000,0x0000ff00,0x000000ff,0xff000000,4096,0,0,0,0};
        using (var writer = new BinaryWriter(File.Create(Path.Combine(dir,String.Format("combined_{0:D4}.DDS",page))))) {
            foreach (uint v in header) writer.Write(v);
            writer.Write(pixels);
        }
        Console.WriteLine("Atlas page {0} saved",page);
    }
    public static void Generate(string font, string dir, int size, int glyphSize, int space, double scale, double offset) {
        if ((size!=1024 && size!=2048 && size!=4096) || glyphSize<8 || glyphSize>128 || space<2 || space>64 ||
            Double.IsNaN(scale)||Double.IsInfinity(scale)||Double.IsNaN(offset)||Double.IsInfinity(offset)||scale<0.05||scale>2||offset< -1||offset>1)
            throw new ArgumentException("Invalid generation parameters");
        if (!Directory.Exists(dir) || Directory.GetFileSystemEntries(dir).Length!=0) throw new IOException("Output directory must exist and be empty");
        var typeface = new GlyphTypeface(new Uri(Path.GetFullPath(font),UriKind.Absolute));
        var codes=typeface.CharacterToGlyphMap.Keys.Where(c=>c>=0 && c<=65535 && !(c>=0xd800 && c<=0xdfff)).OrderBy(c=>c).ToArray();
        if(codes.Length==0 || codes.Length>65535) throw new InvalidOperationException("No supported BMP mappings or too many mappings");
        double em=glyphSize*scale, baseline=em*(typeface.Baseline+offset*typeface.Height);
        double x=space,y=space,line=0; int page=0;
        var sheet=new Sheet(size); var records=new List<Glyph>(); var pen=new Pen(Brushes.Gray,1.5); pen.Freeze();
        foreach(int c in codes) {
            ushort index=typeface.CharacterToGlyphMap[c];
            var geo=typeface.GetGlyphOutline(index,em,em); Rect b=geo.Bounds;
            bool empty=b.IsEmpty || b.Width<=0 || b.Height<=0;
            double w=empty?0:b.Width,h=empty?0:b.Height;
            if (w+2*space>size || h+2*space>size) throw new InvalidOperationException("Glyph does not fit: U+"+c.ToString("X4"));
            if(x+space+w>size || y+space+h>size) { x=space; y+=line+space; line=0; }
            if(y+space+h>size) { SavePage(sheet,size,page,dir); page++; if(page>=256)throw new InvalidOperationException("Atlas page limit reached"); sheet=new Sheet(size); x=space;y=space;line=0; }
            records.Add(new Glyph{Code=(ushort)c,Page=page,W=(float)w,H=(float)h,U=(float)(x/size),S=(float)((x+w)/size),V=(float)(y/size),T=(float)((y+h)/size),X0=(float)(typeface.LeftSideBearings[index]*em),Y0=empty?0:(float)(b.Top+baseline),Advance=(float)(typeface.AdvanceWidths[index]*em)});
            if(!empty) {
                var g=geo.Clone(); var transform=new TransformGroup();
                transform.Children.Add(new TranslateTransform(-b.Left,-b.Top));
                transform.Children.Add(new TranslateTransform(x,y));
                g.Transform=transform; sheet.Context.DrawGeometry(Brushes.White,pen,g);
            }
            x+=w+space; line=Math.Max(line,h);
        }
        SavePage(sheet,size,page,dir);
        using(var writer=new BinaryWriter(File.Create(Path.Combine(dir,"combined.box")))) {
            writer.Write(2);writer.Write(records.Count);writer.Write(page+1);writer.Write((float)glyphSize);
            foreach(var g in records) {writer.Write(g.W);writer.Write(g.H);writer.Write(g.U);writer.Write(g.S);writer.Write(g.V);writer.Write(g.T);writer.Write(g.Page);writer.Write(g.X0);writer.Write(g.Y0);writer.Write(g.Advance);}
            for(int i=0;i<records.Count;i++){writer.Write(records[i].Code);writer.Write((ushort)i);}
        }
        Console.WriteLine("Generated {0} mappings, {1} pages",records.Count,page+1);
    }
}
