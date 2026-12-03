from shutil import rmtree
import subprocess, os, random, ffmpeg, patoolib

from utils import AUDIO, IMAGE, VIDEO, VECTOR, ARCHIVE, AUTOTRACE_VECTOR, AUTOTRACE_IMAGE
from logs import log
from progress import report, run_ffmpeg

class BaseConverter:
    """Base class for the different types of converters
    
    :param str input_file_name: The name of the input file
    :param str type_output_file: The type of the output file
    :param str input_dir: The directory where the input file is located
    :param str output_dir: The directory where the output file will be saved
    :param str input_file: The full path of the input file
    :param str output_file: The full path of the output file"""
    def __init__(self, input_file_name: str, type_output_file: str) -> None:
        """Initialize the BaseConverter class
        
        :param str input_file_name: The name of the input file
        :param str type_output_file: The type of the output file

        :return: None
        """
        self.input_file_name = input_file_name
        self.type_output_file = type_output_file

        self.input_dir = os.path.join(os.path.dirname(__file__), 'uploads')
        self.output_dir = os.path.join(os.path.dirname(__file__), 'output')
        if not os.path.exists(self.output_dir):
            os.makedirs(self.output_dir)
        self.setup_files()

    def setup_files(self):
        """Setup the input and output files"""
        self.input_file = os.path.join(self.input_dir, f"{self.input_file_name}")
        base_name = self.input_file_name.rsplit('.', 1)[0]
        self.output_file = self.get_unique_output_file(base_name, self.type_output_file)
        self.output_file_name = os.path.basename(self.output_file)

    def get_unique_output_file(self, base_name: str, extension: str) -> str:
        """Get a unique output file name
        
        :param str base_name: The base name of the output file
        :param str extension: The extension of the output file
        
        :return: The unique output file name
        :rtype: str"""
        output_file = os.path.join(self.output_dir, f'{base_name}_converted.{extension}')
        while os.path.exists(output_file):
            random_number = random.randint(1, 10000)
            output_file = os.path.join(self.output_dir, f'{base_name}_converted_{random_number}.{extension}')
        return output_file

class ArchiveConverter(BaseConverter):
    """Class for converting archives to another archive format
    
    :param str input_file_name: The name of the input file
    :param str type_output_file: The type of the output file"""
    def __init__(self, input_file_name: str, type_output_file: str) -> None:
        """Initialize the ArchiveConverter class
        
        :param str input_file_name: The name of the input file
        :param str type_output_file: The type of the output file
        
        :return: None"""
        super().__init__(input_file_name, type_output_file)

    def convert(self) -> bool:
        """Extract the input archive and repack it in the requested format

        :return: True if the conversion was successful, False otherwise
        :rtype: bool"""
        unique_dir = os.path.join(self.output_dir, self.get_unique_output_file(self.input_file_name, 'dir'))
        try:
            os.makedirs(unique_dir, exist_ok=True)
            report('Extracting archive')
            patoolib.extract_archive(self.input_file, outdir=unique_dir)
            report('Creating archive')
            # Change the working directory to the unique directory
            cwd = os.getcwd()
            os.chdir(unique_dir)
            try:
                # Create the output archive without including the full path
                patoolib.create_archive(self.output_file, ('.',))
            finally:
                # Always change back to the original working directory
                os.chdir(cwd)
            log(f"Converted {self.input_file_name} to {self.output_file_name}", "INFO")
            return True
        except patoolib.util.PatoolError as e:
            log(f"Error extracting archive: {str(e)}", "ERROR")
            return False
        except Exception as e:
            log(f"An error occurred: {str(e)}", "ERROR")
            log(f"Line: {e.__traceback__.tb_lineno}", "ERROR")
            return False
        finally:
            rmtree(unique_dir, ignore_errors=True)

class ImageToVectorConverter(BaseConverter):
    """Class for converting images to vector files
    
    :param str input_file_name: The name of the input file
    :param str type_output_file: The type of the output file"""
    def __init__(self, input_file_name: str, type_output_file: str) -> None:
        """Initialize the ImageToVectorConverter class
        
        :param str input_file_name: The name of the input file
        :param str type_output_file: The type of the output file"""
        super().__init__(input_file_name, type_output_file)
        ## These options where used for potrace ##
        # self.format_options = {
        #     'pdf': ['-b', 'pdf'],
        #     'dxf': ['-b', 'dxf'],
        #     'geojson': ['-b', 'geojson'],
        #     'pdfpage': ['-b', 'pdfpage'],
        #     'ps': ['-b', 'ps'],
        #     'pgm': ['-b', 'pgm'],
        #     'gimppath': ['-b', 'gimppath'],
        #     'xfig': ['-b', 'xfig'],
        #     'eps': ['-e'],
        #     'svg': ['-s']
        # }

    def convert(self) -> bool:
        """Convert the image to a vector file
        
        :return: True if the conversion was successful, False otherwise
        :rtype: bool"""        
        converter = ClassicConverter(self.input_file, 'bmp')
        if not converter.convert():
            log(f'Error converting file: {self.input_file}', "ERROR")
            return False
        
        bmp_file = converter.output_file

        try:
            # args = self.format_options.get(self.type_output_file, [])
            # subprocess.run(['potrace', bmp_file] + args + ['-o', self.output_file])
            report('Vectorizing')
            script_dir_name = os.path.dirname(os.path.realpath(__file__))
            subprocess.run(['docker', 'run', '--rm', '-v', f"{script_dir_name}:{script_dir_name}", '-w', script_dir_name, AUTOTRACE_IMAGE, '-preserve-width', '-color-count', str(AUTOTRACE_VECTOR[self.type_output_file]), bmp_file, '-output-file', self.output_file, '-output-format', self.type_output_file], check=True)
            log(f'Converted {self.input_file} to {self.output_file}', "DEBUG")
            return True
        except subprocess.CalledProcessError as e:
            log(f'Error during subprocess execution: {e}', "ERROR")
            return False
        except Exception as e:
            log(f'An unexpected error occurred during conversion: {str(e)}', "ERROR")
            return False
        finally:
            if os.path.exists(bmp_file):
                os.remove(bmp_file)
    
class VectorConverter(BaseConverter):
    """Class for converting vector files to another vector format
    
    :param str input_file_name: The name of the input file
    :param str type_output_file: The type of the output file
    :param str type_input_file: The type of the input file"""
    def __init__(self, input_file_name: str, type_output_file: str, type_input_file: str) -> None:
        """Initialize the VectorConverter class
        
        :param str input_file_name: The name of the input file
        :param str type_output_file: The type of the output file
        :param str type_input_file: The type of the input file"""
        self.original_type_output_file = type_output_file
        self.type_input_file = type_input_file
        type_output_file = self.check_format(type_output_file)
        super().__init__(input_file_name, type_output_file)

    def check_format(self, type_output_file: str) -> str:
        """Check if the output format is compatible with the input format
        
        :param str type_output_file: The type of the output file
        
        :return: The corrected output format
        :rtype: str"""
        if type_output_file in IMAGE and type_output_file != "png":
            return "png"
        return type_output_file

    def convert_to_png(self):
        """Convert the input file to a PNG file
        
        :return: True if the conversion was successful, False otherwise
        :rtype: bool"""
        png_output_file = self.get_unique_output_file(self.input_file_name.rsplit('.', 1)[0], 'png')
        try:
            ffmpeg.input(self.input_file).output(png_output_file).run(capture_stdout=True, capture_stderr=True)
            self.input_file = png_output_file
            return True
        except ffmpeg.Error as e:
            error_message = e.stderr.decode() if e.stderr else str(e)
            log(f'Error converting file to PNG: {error_message}', "ERROR")
            return False

    def convert(self) -> bool:
        """Convert the vector file to another vector format
        
        :return: True if the conversion was successful, False otherwise
        :rtype: bool"""
        try:
            if self.type_input_file in IMAGE and not self.input_file.endswith('.png'):
                if not self.convert_to_png():
                    return False
            log(f'Converting {self.input_file} to {self.output_file} (VECTOR)', "DEBUG")
            report('Converting vector')
            subprocess.run(['docker', 'exec', 'inkscape', 'inkscape', self.input_file, '--export-type=' + self.type_output_file, '--export-filename=' + self.output_file], check=True)
            if self.original_type_output_file != self.type_output_file:
                converter = ClassicConverter(self.output_file, self.original_type_output_file)
                if not converter.convert():
                    log(f'Error converting file: {self.output_file}', "ERROR")
                    return False
                self.output_file = converter.output_file
                self.output_file_name = converter.output_file_name
            return True
        except subprocess.CalledProcessError as e:
            log(f'Error during subprocess execution: {e}', "ERROR")
            return False
        except Exception as e:
            log(f'An unexpected error occurred during conversion: {str(e)}', "ERROR")
            return False
    
class ClassicConverter(BaseConverter):
    """Class for converting classic files to another classic format
    
    :param str input_file_name: The name of the input file
    :param str type_output_file: The type of the output file"""
    def __init__(self, input_file_name: str, type_output_file: str) -> None:
        """Initialize the ClassicConverter class
        
        :param str input_file_name: The name of the input file
        :param str type_output_file: The type of the output file"""
        super().__init__(input_file_name, type_output_file)

    def convert(self) -> bool:
        """Convert the classic file to another classic format
        
        :return: True if the conversion was successful, False otherwise
        :rtype: bool"""
        report('Converting')
        try:
            if self.type_output_file == 'rm':
                width, height = self.convert_xbit(16)
                stream = ffmpeg.input(self.input_file).output(self.output_file, vf=f'scale={width}:{height}', strict='-2')
            elif self.type_output_file in AUDIO:
                # Audio only: drop video streams (e.g. .ogg would otherwise get a theora track)
                stream = ffmpeg.input(self.input_file).output(self.output_file, vn=None, strict='-2')
            elif self.type_output_file in IMAGE and self.type_output_file != 'gif':
                # Still image from a video / animated gif: keep only the first frame
                stream = ffmpeg.input(self.input_file).output(self.output_file, vframes=1)
            else:
                stream = ffmpeg.input(self.input_file).output(self.output_file, strict='-2')
            run_ffmpeg(stream, self.input_file)
            log(f'File converted successfully: {self.output_file_name}', "INFO")
            return True
        except ffmpeg.Error as e:
            error_message = e.stderr.decode() if e.stderr else str(e)
            log(f'Error converting file: {error_message}', "ERROR")
            return False
        except Exception as e:
            log(f'An unexpected error occurred: {str(e)}', "ERROR")
            return False
        
    def convert_xbit(self, x: int) -> tuple[int, int]:
        """Convert the input file to a x-bit format

        :param int x: The number of bits

        :return: The width and height of the converted file
        :rtype: tuple[int, int]"""
        probe = ffmpeg.probe(self.input_file)
        video_stream = next((stream for stream in probe['streams'] if stream['codec_type'] == 'video'), None)
        width = int(video_stream['width'])
        height = int(video_stream['height'])
        if width % x != 0:
            width = (width // x) * x
        if height % x != 0:
            height = (height // x) * x
        return width, height
    
class ManageConversion:
    """Class for managing the conversion of files
    
    :param str input_file_name: The name of the input file
    :param str type_output_file: The type of the output file
    :param str type_input_file: The type of the input file"""
    def __init__(self, input_file_name: str, type_output_file: str, type_input_file: str):
        """Initialize the ManageConversion class
        
        :param str input_file_name: The name of the input file
        :param str type_output_file: The type of the output file
        :param str type_input_file: The type of the input file"""
        self.input_file_name = input_file_name
        self.type_output_file = type_output_file
        self.type_input_file = type_input_file

        self.converter = None
        self.convert()

    def convert(self):
        """Convert the input file to the output file"""
        if "(autotrace)" in self.type_output_file:
            type_output_file = self.type_output_file.replace(" (autotrace)", "")
            self.converter = ImageToVectorConverter(self.input_file_name, type_output_file)
        elif self.type_input_file in VECTOR or self.type_output_file in VECTOR:
            self.converter = VectorConverter(self.input_file_name, self.type_output_file, self.type_input_file)
        elif os.path.basename(self.type_input_file) in ARCHIVE or self.type_output_file in ARCHIVE:
            self.converter = ArchiveConverter(self.input_file_name, self.type_output_file)
        else:
            self.converter = ClassicConverter(self.input_file_name, self.type_output_file)