#generate info for piink frame
import socket,os
from PIL import ImageDraw,ImageFont,Image 

class infoGen:
    def __init__(self, frameWidth,frameHeight):
        self.frameWidth = frameWidth
        self.frameHeight = frameHeight
        self.urlQR = None
        self.hostname = None
        self.frameIP = self.getSystemInfo()
        self.generateQR(f"http://{str(self.frameIP)}/")
    def getSystemInfo(self):
        self.hostname = socket.gethostname()
        return self.get_ip_address()
        #return socket.gethostbyname(socket.gethostname() + ".local")
    def get_ip_address(self):
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.connect(("8.8.8.8", 80))
            return s.getsockname()[0]
        except Exception:
            try:
                return socket.gethostbyname(socket.gethostname())
            except Exception:
                return "127.0.0.1"
        finally:
            s.close()
    def generateQR(self,qrData):
        import qrcode
        print(qrData)

        qrSize = 10

        if(len(self.frameIP) > 9):
            qrSize = 8

        qr = qrcode.QRCode(version= 1,error_correction=qrcode.constants.ERROR_CORRECT_L,box_size=qrSize,border=1)
        qr.add_data(qrData)
        qr.make(fit=True)
        img = qr.make_image(fill_color="black", back_color="white")
        pixel_size = getattr(img, "pixel_size", None)
        if hasattr(img, "get_image"):
            img = img.get_image()
        if pixel_size is not None:
            try:
                img.pixel_size = pixel_size
            except Exception:
                pass
        self.urlQR = img
        self.buildImage()
    def deleteImage(self):
        script_directory = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        image_path = os.path.join(script_directory, "img", "infoImage.png")
        try:
            if os.path.exists(image_path):
                os.remove(image_path)
        except OSError:
            pass

    def loadFont(self, size):
        candidates = [
            "FreeSans.ttf",
            "/usr/share/fonts/truetype/freefont/FreeSans.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
        ]
        for candidate in candidates:
            try:
                return ImageFont.truetype(candidate, size)
            except OSError:
                continue
        try:
            return ImageFont.load_default(size=size)
        except TypeError:
            return ImageFont.load_default()

    #build info image for the frame    
    def buildImage(self):
        infoImage = Image.new(mode="RGB", size=(self.frameWidth, self.frameHeight),color=(255,255,255))
        titleFont = self.loadFont(max(1, int(self.urlQR.pixel_size/3)))
        subTitleFont = self.loadFont(max(1, int(self.urlQR.pixel_size/6)))
        ipFont = self.loadFont(max(1, int(self.urlQR.pixel_size/7)))
        font = self.loadFont(max(1, int(self.urlQR.pixel_size/9)))
        infoImage.paste(self.urlQR,(0,0))

        titleSize = int(getattr(titleFont, "size", max(1, int(self.urlQR.pixel_size/3))))
        subSize = int(getattr(subTitleFont, "size", max(1, int(self.urlQR.pixel_size/6))))
        imageDraw = ImageDraw.Draw(infoImage)
        imageDraw.text((self.urlQR.pixel_size + titleSize,0),"PiInk",fill=(0,0,0),font=titleFont)
        imageDraw.line([(self.urlQR.pixel_size+titleSize-int(titleSize/2),titleSize+3),(self.urlQR.pixel_size*2 + titleSize+int(titleSize/2),titleSize+3)],fill=(0,0,0),width=5)
        
        imageDraw.text((self.urlQR.pixel_size+titleSize-int(titleSize/2),titleSize+10),f"[IP]   {self.frameIP}",fill=(0,0,0),font=ipFont)

        lineYPadding = (subSize*3)+int(subSize/3)
        imageDraw.text((self.urlQR.pixel_size+titleSize-int(titleSize/2),lineYPadding),f"[WEB]  {self.hostname}.local",fill=(0,0,0),font=ipFont)
        imageDraw.line([
        (self.urlQR.pixel_size+titleSize-int(titleSize/2),(subSize*3)+int(subSize/2)+(subSize*1)),
        (self.urlQR.pixel_size*2 + titleSize+int(titleSize/2),(subSize*3)+int(subSize/2)+(subSize*1))],fill=(0,0,0),width=5)
        


        self.urlQR.pixel_size += 5; 

        #horizontal borders
        imageDraw.line([(5,self.urlQR.pixel_size),(self.frameWidth-5,self.urlQR.pixel_size)],fill=(0,0,0),width=5)
        imageDraw.line([(5,self.frameHeight-5),(self.frameWidth-5,self.frameHeight-5)],fill=(0,0,0),width=5)
        
        #vertical borders
        imageDraw.line([(5,self.urlQR.pixel_size),(5,self.frameHeight-5)],fill=(0,0,0),width=5)
        imageDraw.line([(self.frameWidth-5,self.urlQR.pixel_size),(self.frameWidth-5,self.frameHeight-5)],fill=(0,0,0),width=5)

        #details thing
        imageDraw.text((self.urlQR.pixel_size,self.urlQR.pixel_size+5),"[Details]",fill=(0,0,0),font=subTitleFont)
        
        detailsText = f"PiInk is an E Ink based picture frame. The E Ink \nframe allows images to remain on the frame while \npower is shut off. The PiInk can be controlled \nby accessing the WebUI listed above via \nthe QR code or at {self.hostname}.local . "
        imageDraw.text((15,self.urlQR.pixel_size+50),detailsText,fill=(0,0,0),font=font)
        self.deleteImage()
        print(self.urlQR.pixel_size)
        print( os.getcwd())
        script_directory = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        image_directory = os.path.join(script_directory, "img")
        os.makedirs(image_directory, exist_ok=True)
        image_path = os.path.join(image_directory, "infoImage.png")
        print(image_path)
        #infoImage.show()
        infoImage.save(image_path)



